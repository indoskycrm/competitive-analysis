"""API keys, Fernet encryption, OAuth state, and public-URL checks."""

import base64
import hashlib
import hmac
import ipaddress
import secrets
import time
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken

from app.config import Settings

USER_AGENT = "CompetitiveAnalysisPOC/1.0 (assignment research; public pages only)"
API_KEY_PREFIX = "ca_"


def new_api_key() -> str:
    return API_KEY_PREFIX + secrets.token_urlsafe(32)


def hash_api_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def _fernet(settings: Settings) -> Fernet:
    if settings.email_encryption_key.strip():
        return Fernet(settings.email_encryption_key.strip().encode("utf-8"))
    digest = hashlib.sha256(settings.secret_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(value: str, settings: Settings) -> str:
    return _fernet(settings).encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt_secret(token: str, settings: Settings) -> str:
    try:
        return _fernet(settings).decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError(
            "Stored email credentials could not be decrypted. Reconnect the account."
        ) from exc


def sign_state(customer_id: str, settings: Settings) -> str:
    timestamp = str(int(time.time()))
    message = f"{customer_id}.{timestamp}"
    signature = hmac.new(
        settings.secret_key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return f"{message}.{signature}"


def verify_state(state: str, settings: Settings, max_age_seconds: int = 900) -> str:
    try:
        customer_id, timestamp, signature = state.rsplit(".", 2)
    except ValueError as exc:
        raise ValueError("OAuth state is invalid.") from exc
    message = f"{customer_id}.{timestamp}"
    expected = hmac.new(
        settings.secret_key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise ValueError("OAuth state is invalid.")
    try:
        age = int(time.time()) - int(timestamp)
    except ValueError as exc:
        raise ValueError("OAuth state is invalid.") from exc
    if age < 0 or age > max_age_seconds:
        raise ValueError("OAuth state has expired. Start the connection again.")
    return customer_id


def secrets_match(provided: str, expected: str) -> bool:
    provided_bytes = provided.encode("utf-8")
    expected_bytes = expected.encode("utf-8")
    if len(provided_bytes) != len(expected_bytes):
        return False
    return hmac.compare_digest(provided_bytes, expected_bytes)


def validate_public_url(url: str) -> str:
    """Reject non-http URLs and obvious local targets. DNS rebinding is checked at fetch time."""
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme not in ("http", "https") or not host:
        raise ValueError("Website must be an http(s) URL with a host.")
    if host in {"localhost", "metadata.google.internal"} or host.endswith(
        (".local", ".internal", ".localhost")
    ):
        raise ValueError("That host is not allowed.")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and _blocked_ip(ip):
        raise ValueError("Private or local addresses are not allowed.")
    return url.strip()


def assert_resolved_host_is_public(hostname: str) -> None:
    import socket

    host = hostname.lower().rstrip(".")
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve host {host}.") from exc
    seen = False
    for info in infos:
        seen = True
        ip = ipaddress.ip_address(info[4][0])
        if _blocked_ip(ip):
            raise ValueError(f"Resolved address for {host} is not allowed.")
    if not seen:
        raise ValueError(f"Could not resolve host {host}.")


def _blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )
