"""Email provider selection and delivery backends."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from utils.mailer import EmailDeliveryError, resolve_email_provider, send_email


def _clear_mail_env(monkeypatch):
    for key in (
        "POSTMARK_API_TOKEN",
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
        "SMTP_USE_TLS",
        "SMTP_USE_SSL",
        "SMTP_SENDER",
        "ARCHIAN_EDITION",
    ):
        monkeypatch.delenv(key, raising=False)


def test_postmark_selected_when_token_set(monkeypatch):
    _clear_mail_env(monkeypatch)
    monkeypatch.setenv("POSTMARK_API_TOKEN", "pm-token")
    assert resolve_email_provider() == "postmark"


def test_smtp_selected_when_token_missing_and_host_set(monkeypatch):
    _clear_mail_env(monkeypatch)
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    assert resolve_email_provider() == "smtp"


def test_postmark_wins_when_both_configured(monkeypatch):
    _clear_mail_env(monkeypatch)
    monkeypatch.setenv("POSTMARK_API_TOKEN", "pm-token")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    assert resolve_email_provider() == "postmark"


def test_community_falls_back_to_console(monkeypatch):
    _clear_mail_env(monkeypatch)
    monkeypatch.setenv("ARCHIAN_EDITION", "community")
    assert resolve_email_provider() == "console"


def test_cloud_without_mailer_is_unconfigured(monkeypatch):
    _clear_mail_env(monkeypatch)
    monkeypatch.setenv("ARCHIAN_EDITION", "cloud")
    assert resolve_email_provider() == "unconfigured"


def test_console_send_succeeds_in_community(monkeypatch, caplog):
    _clear_mail_env(monkeypatch)
    monkeypatch.setenv("ARCHIAN_EDITION", "community")
    with caplog.at_level("INFO", logger="archian.mail"):
        asyncio.run(
            send_email(
                to="user@example.com",
                subject="Your Archian AI Login Code",
                text="Your Archian AI login code is: 123456",
            )
        )
    assert "123456" in caplog.text
    assert "user@example.com" in caplog.text


def test_cloud_send_fails_without_mailer(monkeypatch):
    _clear_mail_env(monkeypatch)
    monkeypatch.setenv("ARCHIAN_EDITION", "cloud")
    with pytest.raises(EmailDeliveryError, match="Email is not configured"):
        asyncio.run(
            send_email(
                to="user@example.com",
                subject="Your Archian AI Login Code",
                text="Your Archian AI login code is: 123456",
            )
        )


def test_postmark_send_uses_http_api(monkeypatch):
    _clear_mail_env(monkeypatch)
    monkeypatch.setenv("POSTMARK_API_TOKEN", "pm-token")
    monkeypatch.setenv("SMTP_SENDER", "noreply@example.com")

    response = MagicMock()
    response.status_code = 200
    response.text = "ok"
    client = AsyncMock()
    client.post = AsyncMock(return_value=response)
    client.__aenter__.return_value = client
    client.__aexit__.return_value = None

    with patch("utils.mailer.httpx.AsyncClient", return_value=client):
        asyncio.run(
            send_email(
                to="user@example.com",
                subject="Hello",
                text="Body",
                html="<p>Body</p>",
            )
        )

    client.post.assert_awaited_once()
    args, kwargs = client.post.await_args
    assert args[0] == "https://api.postmarkapp.com/email"
    assert kwargs["headers"]["X-Postmark-Server-Token"] == "pm-token"
    assert kwargs["json"]["From"] == "noreply@example.com"
    assert kwargs["json"]["To"] == "user@example.com"
    assert kwargs["json"]["HtmlBody"] == "<p>Body</p>"


def test_smtp_send_uses_aiosmtplib(monkeypatch):
    _clear_mail_env(monkeypatch)
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_SENDER", "noreply@example.com")
    monkeypatch.setenv("SMTP_USERNAME", "mailer")
    monkeypatch.setenv("SMTP_PASSWORD", "secret")

    send_mock = AsyncMock()
    with patch("utils.mailer.aiosmtplib.send", send_mock):
        asyncio.run(
            send_email(
                to="user@example.com",
                subject="Hello",
                text="Body",
                html="<p>Body</p>",
            )
        )

    send_mock.assert_awaited_once()
    kwargs = send_mock.await_args.kwargs
    assert kwargs["hostname"] == "smtp.example.com"
    assert kwargs["port"] == 587
    assert kwargs["username"] == "mailer"
    assert kwargs["password"] == "secret"
    assert kwargs["start_tls"] is True
    assert kwargs["use_tls"] is False
    message = send_mock.await_args.args[0]
    assert message["From"] == "noreply@example.com"
    assert message["To"] == "user@example.com"
    assert message["Subject"] == "Hello"


def test_real_send_requires_smtp_sender(monkeypatch):
    _clear_mail_env(monkeypatch)
    monkeypatch.setenv("POSTMARK_API_TOKEN", "pm-token")
    with pytest.raises(EmailDeliveryError, match="SMTP_SENDER"):
        asyncio.run(send_email(to="user@example.com", subject="Hello", text="Body"))
