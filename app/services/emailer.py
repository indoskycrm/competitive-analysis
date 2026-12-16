"""Send a finished report from the customer's own mailbox."""

import base64
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

import httpx

from app.config import Settings, get_settings
from app.models import EmailConnection
from app.security import decrypt_secret, encrypt_secret
from app.services.report import markdown_to_html


class EmailDeliveryError(RuntimeError):
    pass


def verify_smtp(host: str, port: int, username: str, password: str, use_tls: bool) -> None:
    try:
        with smtplib.SMTP(host, port, timeout=20) as smtp:
            smtp.ehlo()
            if use_tls:
                smtp.starttls()
                smtp.ehlo()
            smtp.login(username, password)
    except smtplib.SMTPAuthenticationError as exc:
        raise EmailDeliveryError("SMTP authentication failed.") from exc
    except Exception as exc:
        raise EmailDeliveryError(f"Could not connect to the SMTP server: {exc.__class__.__name__}.") from exc


def send_customer_email(
    connection: EmailConnection,
    recipient: str,
    subject: str,
    body_markdown: str,
    settings: Settings | None = None,
) -> None:
    settings = settings or get_settings()
    message = EmailMessage()
    message["From"] = connection.sender_email
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body_markdown)
    message.add_alternative(markdown_to_html(body_markdown), subtype="html")
    if connection.provider == "smtp":
        _send_smtp(connection, message, settings)
        return
    if connection.provider == "gmail":
        _send_gmail(connection, message, settings)
        return
    raise EmailDeliveryError("This email connection type is not supported.")


def _send_smtp(connection: EmailConnection, message: EmailMessage, settings: Settings) -> None:
    try:
        password = decrypt_secret(connection.secret_encrypted, settings)
    except ValueError as exc:
        raise EmailDeliveryError(str(exc)) from exc
    try:
        with smtplib.SMTP(connection.smtp_host, connection.smtp_port or 587, timeout=30) as smtp:
            smtp.ehlo()
            if connection.use_tls:
                smtp.starttls()
                smtp.ehlo()
            smtp.login(connection.smtp_username or connection.sender_email, password)
            smtp.send_message(message)
    except smtplib.SMTPAuthenticationError as exc:
        raise EmailDeliveryError("SMTP authentication failed.") from exc
    except EmailDeliveryError:
        raise
    except Exception as exc:
        raise EmailDeliveryError(f"Email delivery failed: {exc.__class__.__name__}.") from exc


def _send_gmail(connection: EmailConnection, message: EmailMessage, settings: Settings) -> None:
    token = _gmail_access_token(connection, settings)
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
    try:
        response = httpx.post(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
            headers={"Authorization": f"Bearer {token}"},
            json={"raw": raw},
            timeout=30,
        )
    except httpx.HTTPError as exc:
        raise EmailDeliveryError("Gmail rejected the send request before a response.") from exc
    if response.status_code >= 400:
        raise EmailDeliveryError(f"Gmail send failed (HTTP {response.status_code}).")


def _gmail_access_token(connection: EmailConnection, settings: Settings) -> str:
    expiry = connection.access_token_expiry
    if connection.access_token_encrypted and expiry is not None:
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if expiry > datetime.now(timezone.utc) + timedelta(seconds=60):
            try:
                return decrypt_secret(connection.access_token_encrypted, settings)
            except ValueError as exc:
                raise EmailDeliveryError(str(exc)) from exc
    if not settings.google_client_id or not settings.google_client_secret:
        raise EmailDeliveryError("Google OAuth client settings are missing.")
    try:
        refresh = decrypt_secret(connection.secret_encrypted, settings)
    except ValueError as exc:
        raise EmailDeliveryError(str(exc)) from exc
    try:
        response = httpx.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "refresh_token": refresh,
                "grant_type": "refresh_token",
            },
            timeout=20,
        )
    except httpx.HTTPError as exc:
        raise EmailDeliveryError("Gmail token refresh failed.") from exc
    if response.status_code != 200:
        raise EmailDeliveryError("Gmail token refresh failed. Reconnect the account.")
    payload = response.json()
    access = payload.get("access_token")
    if not access:
        raise EmailDeliveryError("Gmail token refresh failed. Reconnect the account.")
    connection.access_token_encrypted = encrypt_secret(access, settings)
    expires_in = int(payload.get("expires_in") or 3600)
    connection.access_token_expiry = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
    return access
