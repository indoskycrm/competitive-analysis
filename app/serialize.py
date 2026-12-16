"""Shape analysis rows for API responses. Secrets and raw HTML stay out."""

import json

from app.models import Analysis


def serialize_analysis(analysis: Analysis) -> dict:
    evidence_doc = _loads(analysis.evidence_json)
    report = _loads(analysis.report_json)
    evidence = []
    if evidence_doc:
        for page in evidence_doc.get("pages") or []:
            evidence.append(
                {
                    "role": page.get("role"),
                    "name": page.get("name"),
                    "url": page.get("final_url") or page.get("requested_url"),
                    "http_status": page.get("http_status"),
                    "title": page.get("title"),
                    "error": page.get("error"),
                    "excerpt": str(page.get("text") or "")[:500],
                }
            )
    priorities = _loads(analysis.priorities_json)
    if not isinstance(priorities, list):
        priorities = []
    return {
        "id": analysis.id,
        "status": analysis.status,
        "error_message": analysis.error_message,
        "email_status": analysis.email_status,
        "email_error": analysis.email_error,
        "email_sent_at": analysis.email_sent_at,
        "company_name": analysis.company_name,
        "company_website": analysis.company_website,
        "company_description": analysis.company_description,
        "competitors": [
            {"name": analysis.competitor_1_name, "website": analysis.competitor_1_website},
            {"name": analysis.competitor_2_name, "website": analysis.competitor_2_website},
        ],
        "priorities": priorities,
        "recipient_email": analysis.recipient_email,
        "auto_deliver": analysis.auto_deliver,
        "report": report,
        "report_markdown": analysis.report_markdown,
        "evidence": evidence,
        "created_at": analysis.created_at,
        "updated_at": analysis.updated_at,
        "completed_at": analysis.completed_at,
    }


def _loads(raw: str | None):
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None
