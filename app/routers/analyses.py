"""Create an analysis, read its status, and request email delivery."""

import json
from datetime import timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.deps import get_current_customer
from app.models import Analysis, Customer, utcnow
from app.schemas import AnalysisCreate, AnalysisOut, DeliverRequest
from app.security import validate_public_url
from app.serialize import serialize_analysis
from app.services.n8n_client import N8nTriggerError, trigger_n8n
from app.services.pipeline import deliver_report, run_inline

router = APIRouter(prefix="/analyses", tags=["analyses"])


def _owned_or_404(db: Session, customer: Customer, analysis_id: str) -> Analysis:
    analysis = (
        db.query(Analysis)
        .filter(Analysis.id == analysis_id, Analysis.customer_id == customer.id)
        .one_or_none()
    )
    if analysis is None:
        raise HTTPException(status_code=404, detail="Analysis not found.")
    return analysis


def _expire_if_needed(db: Session, analysis: Analysis) -> None:
    settings = get_settings()
    if settings.execution_mode != "n8n" or analysis.status not in ("queued", "running"):
        return
    updated = analysis.updated_at
    if updated is None:
        return
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    age = (utcnow() - updated).total_seconds()
    if age > settings.analysis_timeout_seconds:
        analysis.status = "failed"
        analysis.error_message = "Timed out waiting for the n8n workflow callback."
        analysis.updated_at = utcnow()
        db.commit()


@router.post("", response_model=AnalysisOut, status_code=201)
def create_analysis(
    payload: AnalysisCreate,
    background_tasks: BackgroundTasks,
    customer: Customer = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> AnalysisOut:
    try:
        company_website = validate_public_url(payload.company_website)
        websites = [validate_public_url(item.website) for item in payload.competitors]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    priorities = [item.strip() for item in payload.priorities if item.strip()]
    for item in priorities:
        if len(item) > 80:
            raise HTTPException(status_code=422, detail="Each priority must be 80 characters or fewer.")
    analysis = Analysis(
        customer_id=customer.id,
        company_name=payload.company_name.strip(),
        company_website=company_website,
        company_description=(payload.company_description or None),
        competitor_1_name=payload.competitors[0].name.strip(),
        competitor_1_website=websites[0],
        competitor_2_name=payload.competitors[1].name.strip(),
        competitor_2_website=websites[1],
        priorities_json=json.dumps(priorities),
        recipient_email=str(payload.recipient_email),
        auto_deliver=payload.auto_deliver,
        status="queued",
        email_status="not_requested",
        updated_at=utcnow(),
    )
    db.add(analysis)
    db.commit()
    db.refresh(analysis)
    settings = get_settings()
    if settings.execution_mode == "inline":
        background_tasks.add_task(run_inline, analysis.id)
    elif settings.execution_mode == "n8n":
        # Commit running before the webhook call: the workflow may call back very quickly.
        analysis.status = "running"
        analysis.updated_at = utcnow()
        db.commit()
        try:
            trigger_n8n(analysis)
        except N8nTriggerError as exc:
            db.refresh(analysis)
            if analysis.status == "running":
                analysis.status = "failed"
                analysis.error_message = str(exc)[:2000]
                analysis.updated_at = utcnow()
                db.commit()
    else:
        analysis.status = "failed"
        analysis.error_message = f"Unknown EXECUTION_MODE '{settings.execution_mode}'."
        analysis.updated_at = utcnow()
        db.commit()
    db.refresh(analysis)
    return serialize_analysis(analysis)


@router.get("", response_model=list[AnalysisOut])
def list_analyses(
    customer: Customer = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = (
        db.query(Analysis)
        .filter(Analysis.customer_id == customer.id)
        .order_by(Analysis.created_at.desc())
        .all()
    )
    for row in rows:
        _expire_if_needed(db, row)
    return [serialize_analysis(row) for row in rows]


@router.get("/{analysis_id}", response_model=AnalysisOut)
def get_analysis(
    analysis_id: str,
    customer: Customer = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> dict:
    analysis = _owned_or_404(db, customer, analysis_id)
    _expire_if_needed(db, analysis)
    return serialize_analysis(analysis)


@router.post("/{analysis_id}/deliver", response_model=AnalysisOut)
def deliver_analysis(
    analysis_id: str,
    payload: DeliverRequest | None = None,
    customer: Customer = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> Response:
    analysis = _owned_or_404(db, customer, analysis_id)
    if analysis.status != "completed":
        raise HTTPException(
            status_code=409,
            detail=f"Analysis status is {analysis.status}. A report can be sent only after it is completed.",
        )
    if payload and payload.recipient_email:
        analysis.recipient_email = str(payload.recipient_email)
        db.commit()
    if analysis.email_status == "sent":
        return JSONResponse(status_code=200, content=jsonable_encoder(serialize_analysis(analysis)))
    deliver_report(db, analysis)
    db.refresh(analysis)
    code = 200 if analysis.email_status == "sent" else 502
    return JSONResponse(status_code=code, content=jsonable_encoder(serialize_analysis(analysis)))
