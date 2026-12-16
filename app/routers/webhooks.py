"""n8n posts research text here. The shared secret is the only caller check."""

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import Analysis, utcnow
from app.schemas import EvidenceCallback
from app.security import secrets_match
from app.serialize import serialize_analysis
from app.services.pipeline import complete_analysis

router = APIRouter(prefix="/webhooks/n8n", tags=["webhooks"])


@router.post("/evidence")
def receive_evidence(
    payload: EvidenceCallback,
    db: Session = Depends(get_db),
    x_callback_secret: str | None = Header(default=None),
) -> dict:
    settings = get_settings()
    provided = x_callback_secret or ""
    if not secrets_match(provided, settings.n8n_callback_secret):
        raise HTTPException(status_code=401, detail="Invalid callback secret.")
    analysis = db.get(Analysis, payload.analysis_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail="Analysis not found.")
    if analysis.status in ("completed", "failed"):
        raise HTTPException(status_code=409, detail="Analysis already finished.")
    if payload.status == "failed":
        analysis.status = "failed"
        analysis.error_message = (payload.error or "n8n workflow reported failure.")[:2000]
        analysis.updated_at = utcnow()
        db.commit()
        return serialize_analysis(analysis)
    pages = []
    for page in payload.pages:
        item = page.model_dump()
        item["text"] = str(item.get("text") or "")[:6000]
        pages.append(item)
    evidence = {
        "pages": pages,
        "limitations": list(payload.limitations),
        "gathered_by": "n8n",
    }
    complete_analysis(db, analysis, evidence)
    db.refresh(analysis)
    return serialize_analysis(analysis)
