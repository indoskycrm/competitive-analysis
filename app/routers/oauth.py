"""Browser return path for Gmail. The signed state selects the customer, not a request body."""

from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import Customer, EmailConnection, utcnow
from app.security import encrypt_secret, verify_state

router = APIRouter(tags=["email"])


@router.get("/oauth/gmail/callback", response_class=HTMLResponse)
def gmail_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    if error:
        return _page("Gmail connection was cancelled.", error)
    if not code or not state:
        raise HTTPException(status_code=400, detail="Missing OAuth code or state.")
    settings = get_settings()
    try:
        customer_id = verify_state(state, settings)
    except ValueError as exc:
        return _page("Gmail connection failed.", str(exc))
    customer = db.get(Customer, customer_id)
    if customer is None:
        return _page("Gmail connection failed.", "The customer for this connection no longer exists.")
    try:
        token_response = httpx.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=20,
        )
    except httpx.HTTPError:
        return _page("Gmail connection failed.", "The token exchange did not complete.")
    if token_response.status_code != 200:
        return _page("Gmail connection failed.", "Google rejected the authorization code.")
    token_body = token_response.json()
    refresh = token_body.get("refresh_token")
    access = token_body.get("access_token")
    if not refresh or not access:
        return _page(
            "Gmail connection failed.",
            "Google did not return a refresh token. Remove the app's access in the Google Account and connect again.",
        )
    try:
        profile = httpx.get(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {access}"},
            timeout=20,
        )
    except httpx.HTTPError:
        return _page("Gmail connection failed.", "The Gmail profile could not be read.")
    if profile.status_code != 200:
        return _page("Gmail connection failed.", "The Gmail profile could not be read.")
    sender = profile.json().get("email")
    if not sender:
        return _page("Gmail connection failed.", "Google did not return an email address.")
    db.query(EmailConnection).filter(EmailConnection.customer_id == customer.id).delete()
    expires_in = int(token_body.get("expires_in") or 3600)
    connection = EmailConnection(
        customer_id=customer.id,
        provider="gmail",
        sender_email=sender,
        secret_encrypted=encrypt_secret(refresh, settings),
        access_token_encrypted=encrypt_secret(access, settings),
        access_token_expiry=datetime.now(timezone.utc) + timedelta(seconds=expires_in),
        status="active",
        updated_at=utcnow(),
    )
    db.add(connection)
    db.commit()
    return _page("Gmail connected.", f"{sender} can send this customer's reports. You can close this window.")


def _page(title: str, message: str) -> HTMLResponse:
    safe_title = _escape(title)
    safe_message = _escape(message)
    html = (
        "<!DOCTYPE html><html><body style=\"font-family: Georgia, serif; margin: 2rem;\">"
        f"<h1>{safe_title}</h1><p>{safe_message}</p></body></html>"
    )
    return HTMLResponse(html)


def _escape(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
