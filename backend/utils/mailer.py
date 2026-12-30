"""Outbound email delivery for Archian AI.

Provider selection (read at send time):
1. Postmark when POSTMARK_API_TOKEN is set
2. SMTP when SMTP_HOST is set
3. Community console log when neither is set
4. Cloud with neither raises EmailDeliveryError
"""
from __future__ import annotations

import logging
import os
from email.message import EmailMessage
from typing import Optional

import aiosmtplib
import httpx

logger = logging.getLogger("archian.mail")

POSTMARK_URL = "https://api.postmarkapp.com/email"
_TRUE = {"1", "true", "yes", "on"}


class EmailDeliveryError(Exception):
    """Raised when email cannot be delivered."""


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def _env_flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return default
    return str(raw).strip().lower() in _TRUE


def _edition() -> str:
    raw = _env("ARCHIAN_EDITION", "community").lower()
    return raw if raw in ("cloud", "community") else "community"


def resolve_email_provider() -> str:
    """Return postmark, smtp, console, or unconfigured."""
    if _env("POSTMARK_API_TOKEN"):
        return "postmark"
    if _env("SMTP_HOST"):
        return "smtp"
    if _edition() == "cloud":
        return "unconfigured"
    return "console"


def log_email_provider() -> str:
    provider = resolve_email_provider()
    logger.info("Email provider: %s", provider)
    return provider


def _from_address() -> str:
    sender = _env("SMTP_SENDER")
    if not sender or sender == "login@yourdomain.com":
        raise EmailDeliveryError(
            "SMTP_SENDER must be set to a real From address before sending email."
        )
    return sender


async def send_email(
    *,
    to: str,
    subject: str,
    text: str,
    html: Optional[str] = None,
) -> None:
    provider = resolve_email_provider()
    if provider == "postmark":
        await _send_postmark(to=to, subject=subject, text=text, html=html)
        return
    if provider == "smtp":
        await _send_smtp(to=to, subject=subject, text=text, html=html)
        return
    if provider == "console":
        _send_console(to=to, subject=subject, text=text, html=html)
        return
    raise EmailDeliveryError(
        "Email is not configured. Set POSTMARK_API_TOKEN or SMTP_HOST."
    )


async def _send_postmark(
    *,
    to: str,
    subject: str,
    text: str,
    html: Optional[str],
) -> None:
    token = _env("POSTMARK_API_TOKEN")
    payload = {
        "From": _from_address(),
        "To": to,
        "Subject": subject,
        "TextBody": text,
    }
    if html:
        payload["HtmlBody"] = html
    headers = {
        "X-Postmark-Server-Token": token,
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(POSTMARK_URL, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        raise EmailDeliveryError(f"Postmark request failed: {exc}") from exc
    if response.status_code != 200:
        raise EmailDeliveryError(f"Postmark error: {response.text}")


async def _send_smtp(
    *,
    to: str,
    subject: str,
    text: str,
    html: Optional[str],
) -> None:
    host = _env("SMTP_HOST")
    if not host:
        raise EmailDeliveryError("SMTP_HOST is required for SMTP delivery.")
    try:
        port = int(_env("SMTP_PORT", "587") or "587")
    except ValueError as exc:
        raise EmailDeliveryError("SMTP_PORT must be an integer.") from exc

    use_ssl = _env_flag("SMTP_USE_SSL", False)
    use_tls = _env_flag("SMTP_USE_TLS", True)
    username = _env("SMTP_USERNAME") or None
    password = os.getenv("SMTP_PASSWORD")
    if password is not None:
        password = password.strip() or None

    message = EmailMessage()
    message["From"] = _from_address()
    message["To"] = to
    message["Subject"] = subject
    message.set_content(text or "")
    if html:
        message.add_alternative(html, subtype="html")

    try:
        await aiosmtplib.send(
            message,
            hostname=host,
            port=port,
            username=username,
            password=password,
            use_tls=use_ssl,
            start_tls=False if use_ssl else use_tls,
        )
    except Exception as exc:
        raise EmailDeliveryError(f"SMTP error: {exc}") from exc


def _send_console(
    *,
    to: str,
    subject: str,
    text: str,
    html: Optional[str],
) -> None:
    sender = _env("SMTP_SENDER") or "(unset SMTP_SENDER)"
    logger.info(
        "Console email\nFrom: %s\nTo: %s\nSubject: %s\n%s",
        sender,
        to,
        subject,
        text or "",
    )
    if html:
        logger.debug("Console email HTML body omitted from info log (%s chars)", len(html))
