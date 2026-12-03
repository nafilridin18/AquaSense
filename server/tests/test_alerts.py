"""E-mail alerts over HTTPS (Resend / Brevo): payloads, failures, never raising, never leaking keys."""
import json
import time
from dataclasses import replace
from datetime import datetime, timezone

import httpx
import pytest

from app.alerts import AlertSender, parse_from, pump_no_effect_message
from app.config import load_settings

SECRET = "re_SECRET_KEY_123"


def settings(**kw):
    base = dict(email_provider="resend", email_api_key=SECRET, alert_to_email="owner@example.com",
                alert_from="AquaSense AI <alerts@example.com>")
    base.update(kw)
    return replace(load_settings(), **base)


def sender(handler, **kw):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return AlertSender(settings(**kw), client=client)


def test_resend_request_shape():
    seen = {}

    def handler(request):
        seen.update(url=str(request.url), auth=request.headers["authorization"], body=json.loads(request.content),
                    timeout=request.extensions["timeout"]["read"])
        return httpx.Response(200, json={"id": "abc"})

    outcome = sender(handler).send("Subject", "Body text")
    assert outcome.status == "sent"
    assert seen["url"] == "https://api.resend.com/emails"
    assert seen["auth"] == f"Bearer {SECRET}"
    assert seen["body"] == {"from": "AquaSense AI <alerts@example.com>", "to": ["owner@example.com"],
                            "subject": "Subject", "text": "Body text"}
    assert seen["timeout"] == 10.0


def test_brevo_request_shape():
    seen = {}

    def handler(request):
        seen.update(url=str(request.url), key=request.headers["api-key"], body=json.loads(request.content))
        return httpx.Response(201, json={"messageId": "<x>"})

    outcome = sender(handler, email_provider="brevo").send("Subject", "Body text")
    assert outcome.status == "sent"
    assert seen["url"] == "https://api.brevo.com/v3/smtp/email" and seen["key"] == SECRET
    assert seen["body"] == {"sender": {"name": "AquaSense AI", "email": "alerts@example.com"},
                            "to": [{"email": "owner@example.com"}], "subject": "Subject", "textContent": "Body text"}


@pytest.mark.parametrize("value,expected", [
    ("Aqua <a@b.com>", ("Aqua", "a@b.com")),
    ("a@b.com", ("AquaSense AI", "a@b.com")),
    ("  <a@b.com> ", ("AquaSense AI", "a@b.com")),
])
def test_parse_from(value, expected):
    assert parse_from(value) == expected


@pytest.mark.parametrize("missing", ["email_api_key", "alert_to_email", "alert_from"])
def test_not_configured_makes_no_request(missing):
    calls = []
    s = sender(lambda r: calls.append(r) or httpx.Response(200), **{missing: None})
    outcome = s.send("S", "B")
    assert outcome.status == "not_configured" and calls == [] and not s.configured


def test_http_error_is_a_failure_and_does_not_leak_the_key():
    outcome = sender(lambda r: httpx.Response(403, text="domain not verified")).send("S", "B")
    assert outcome.status == "failed" and "403" in outcome.detail and "domain not verified" in outcome.detail
    assert SECRET not in outcome.detail


def test_network_errors_never_raise():
    def boom(request):
        raise httpx.ConnectTimeout("timed out")

    outcome = sender(boom).send("S", "B")
    assert outcome.status == "failed" and "ConnectTimeout" in outcome.detail and SECRET not in outcome.detail


def test_unknown_provider_is_reported():
    outcome = sender(lambda r: httpx.Response(200), email_provider="smtp").send("S", "B")
    assert outcome.status == "failed" and "unsupported" in outcome.detail


def test_send_async_calls_back_without_blocking():
    def slow(request):
        time.sleep(0.3)
        return httpx.Response(200, json={})

    results = []
    started = time.perf_counter()
    thread = sender(slow).send_async("S", "B", on_done=results.append)
    assert time.perf_counter() - started < 0.2            # the caller is not held up
    thread.join(5)
    assert results and results[0].status == "sent"


def test_a_crashing_callback_does_not_kill_the_sender():
    thread = sender(lambda r: httpx.Response(200)).send_async("S", "B", on_done=lambda o: 1 / 0)
    thread.join(5)
    assert not thread.is_alive()


def test_pump_no_effect_message_content():
    subject, text = pump_no_effect_message("aquasense-1", 3, 41.0, datetime(2026, 11, 11, 18, 5, tzinfo=timezone.utc), 2.0, 180)
    assert "aquasense-1" in subject
    assert "3 times in a row" in text and "2 points" in text and "3 min" in text
    assert "41 %" in text and "2026-11-12 00:05 (Asia/Dhaka)" in text
    assert "tank" in text and "pump_no_effect" in text
