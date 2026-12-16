"""Connect the authenticated customer's own mailbox. One connection per customer."""

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.deps import get_current_customer
from app.models import Customer, EmailConnection, utcnow
from app.schemas import EmailConnectionOut, GmailStartOut, SmtpConnect
from app.security import encrypt_secret, sign_state
from app.services.emailer import EmailDeliveryError, verify_smtp

router = APIRouter(prefix="/me/email", tags=["email"])


def _out(connection: EmailConnection | None) -> EmailConnectionOut:
    if connection is None:
        return EmailConnectionOut(connected=False)
    return EmailConnectionOut(
        connected=True,
        provider=connection.provider,
        sender_email=connection.sender_email,
        smtp_host=connection.smtp_host,
        smtp_port=connection.smtp_port,
        smtp_username=connection.smtp_username,
        use_tls=connection.use_tls,
        status=connection.status,
    )


@router.get("", response_model=EmailConnectionOut)
def read_connection(
    customer: Customer = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> EmailConnectionOut:
    connection = (
        db.query(EmailConnection).filter(EmailConnection.customer_id == customer.id).one_or_none()
    )
    return _out(connection)


@router.delete("", status_code=204)
def delete_connection(
    customer: Customer = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> None:
    db.query(EmailConnection).filter(EmailConnection.customer_id == customer.id).delete()
    db.commit()


@router.post("/smtp", response_model=EmailConnectionOut)
def connect_smtp(
    payload: SmtpConnect,
    customer: Customer = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> EmailConnectionOut:
    if payload.verify_connection:
        try:
            verify_smtp(
                payload.smtp_host,
                payload.smtp_port,
                payload.username,
                payload.password,
                payload.use_tls,
            )
        except EmailDeliveryError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    settings = get_settings()
    db.query(EmailConnection).filter(EmailConnection.customer_id == customer.id).delete()
    connection = EmailConnection(
        customer_id=customer.id,
        provider="smtp",
        sender_email=str(payload.sender_email),
        smtp_host=payload.smtp_host,
        smtp_port=payload.smtp_port,
        smtp_username=payload.username,
        use_tls=payload.use_tls,
        secret_encrypted=encrypt_secret(payload.password, settings),
        status="active",
        updated_at=utcnow(),
    )
    db.add(connection)
    db.commit()
    db.refresh(connection)
    return _out(connection)


@router.get("/gmail/start", response_model=GmailStartOut)
def start_gmail(customer: Customer = Depends(get_current_customer)) -> GmailStartOut:
    settings = get_settings()
    if not settings.google_client_id or not settings.google_client_secret:
        raise HTTPException(
            status_code=400,
            detail=(
                "Google OAuth is not configured. Set GOOGLE_CLIENT_ID and "
                "GOOGLE_CLIENT_SECRET, or connect SMTP instead."
            ),
        )
    query = urlencode(
        {
            "client_id": settings.google_client_id,
            "redirect_uri": settings.google_redirect_uri,
            "response_type": "code",
            "scope": "https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/userinfo.email",
            "access_type": "offline",
            "prompt": "consent",
            "state": sign_state(customer.id, settings),
        }
    )
    return GmailStartOut(authorization_url=f"https://accounts.google.com/o/oauth2/v2/auth?{query}")
