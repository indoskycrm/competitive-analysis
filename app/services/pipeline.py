"""Shared completion path for the inline runner and the n8n callback."""

import json
import logging

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Analysis, EmailConnection, utcnow
from app.services import emailer
from app.services.emailer import EmailDeliveryError
from app.services.llm import SynthesisError, synthesize
from app.services.report import render_markdown
from app.services.research import collect_evidence

logger = logging.getLogger("app.pipeline")


def run_inline(analysis_id: str) -> None:
    db = SessionLocal()
    try:
        analysis = db.get(Analysis, analysis_id)
        if analysis is None:
            return
        analysis.status = "running"
        analysis.updated_at = utcnow()
        analysis.error_message = None
        db.commit()
        evidence = collect_evidence(
            company_name=analysis.company_name,
            company_website=analysis.company_website,
            company_description=analysis.company_description,
            competitors=[
                {"name": analysis.competitor_1_name, "website": analysis.competitor_1_website},
                {"name": analysis.competitor_2_name, "website": analysis.competitor_2_website},
            ],
            priorities=json.loads(analysis.priorities_json or "[]"),
        )
        complete_analysis(db, analysis, evidence)
    except Exception as exc:
        logger.exception("Inline analysis %s failed", analysis_id)
        db.rollback()
        analysis = db.get(Analysis, analysis_id)
        if analysis is not None and analysis.status != "completed":
            analysis.status = "failed"
            analysis.error_message = f"Inline run failed: {exc.__class__.__name__}: {exc}"[:2000]
            analysis.updated_at = utcnow()
            db.commit()
    finally:
        db.close()


def complete_analysis(db: Session, analysis: Analysis, evidence: dict) -> None:
    evidence["self_reported_description"] = analysis.company_description
    analysis.evidence_json = json.dumps(evidence)
    pages = evidence.get("pages") or []
    usable = [page for page in pages if str(page.get("text") or "").strip()]
    if not usable:
        analysis.status = "failed"
        detail = " ".join(evidence.get("limitations") or [])
        analysis.error_message = (
            "Research failed: no readable public page text was collected. " + detail
        )[:2000]
        analysis.updated_at = utcnow()
        db.commit()
        logger.info("Analysis %s failed with no readable pages", analysis.id)
        return
    try:
        report = synthesize(analysis, evidence)
    except SynthesisError as exc:
        analysis.status = "failed"
        analysis.error_message = f"Analysis failed during synthesis: {exc}"[:2000]
        analysis.updated_at = utcnow()
        db.commit()
        logger.info("Analysis %s synthesis failed", analysis.id)
        return
    analysis.report_json = json.dumps(report)
    analysis.report_markdown = render_markdown(report, analysis)
    analysis.status = "completed"
    analysis.error_message = None
    analysis.completed_at = utcnow()
    analysis.updated_at = utcnow()
    db.commit()
    logger.info("Analysis %s completed", analysis.id)
    if analysis.auto_deliver:
        deliver_report(db, analysis)


def deliver_report(db: Session, analysis: Analysis) -> Analysis:
    if analysis.status != "completed" or not analysis.report_markdown:
        analysis.email_status = "failed"
        analysis.email_error = "Report is not ready to send."
        analysis.updated_at = utcnow()
        db.commit()
        return analysis
    analysis.email_status = "pending"
    analysis.email_error = None
    analysis.updated_at = utcnow()
    db.commit()
    connection = (
        db.query(EmailConnection)
        .filter(
            EmailConnection.customer_id == analysis.customer_id,
            EmailConnection.status == "active",
        )
        .one_or_none()
    )
    if connection is None:
        analysis.email_status = "failed"
        analysis.email_error = "No active email connection for this customer."
        analysis.updated_at = utcnow()
        db.commit()
        return analysis
    if analysis.recipient_email.strip().lower() == connection.sender_email.strip().lower():
        analysis.email_status = "failed"
        analysis.email_error = "Recipient must be different from the connected sender account."
        analysis.updated_at = utcnow()
        db.commit()
        return analysis
    subject = (
        f"Competitive analysis: {analysis.company_name} vs "
        f"{analysis.competitor_1_name} and {analysis.competitor_2_name}"
    )
    try:
        emailer.send_customer_email(
            connection,
            analysis.recipient_email,
            subject,
            analysis.report_markdown,
        )
    except EmailDeliveryError as exc:
        analysis.email_status = "failed"
        analysis.email_error = str(exc)[:2000]
        analysis.email_sent_at = None
        analysis.updated_at = utcnow()
        db.commit()
        logger.info("Analysis %s email failed", analysis.id)
        return analysis
    analysis.email_status = "sent"
    analysis.email_error = None
    analysis.email_sent_at = utcnow()
    analysis.updated_at = utcnow()
    db.commit()
    logger.info("Analysis %s email sent", analysis.id)
    return analysis
