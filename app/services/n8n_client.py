"""Start one n8n production webhook. The payload has no mailbox secrets and no callback secret."""

import httpx

from app.config import get_settings
from app.models import Analysis


class N8nTriggerError(RuntimeError):
    pass


def trigger_n8n(analysis: Analysis) -> None:
    settings = get_settings()
    payload = {
        "analysis_id": analysis.id,
        "callback_url": settings.n8n_callback_url,
        "company": {
            "name": analysis.company_name,
            "website": analysis.company_website,
            "description": analysis.company_description or "",
        },
        "competitors": [
            {"name": analysis.competitor_1_name, "website": analysis.competitor_1_website},
            {"name": analysis.competitor_2_name, "website": analysis.competitor_2_website},
        ],
        "priorities": _priorities(analysis),
    }
    try:
        response = httpx.post(settings.n8n_webhook_url, json=payload, timeout=15)
    except httpx.HTTPError as exc:
        raise N8nTriggerError(
            f"Failed to trigger n8n workflow: {exc.__class__.__name__}."
        ) from exc
    if response.status_code >= 400:
        raise N8nTriggerError(
            f"Failed to trigger n8n workflow: HTTP {response.status_code}."
        )


def _priorities(analysis: Analysis) -> list:
    import json

    try:
        data = json.loads(analysis.priorities_json or "[]")
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []
