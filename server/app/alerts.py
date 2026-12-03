"""Email alerts over an HTTPS email API.

Render's free web services block the SMTP ports (25, 465, 587), so mail is sent through an
HTTPS API instead: Resend or Brevo (``EMAIL_PROVIDER``). Keys only come from environment
variables (EMAIL_API_KEY, ALERT_TO_EMAIL, ALERT_FROM); they are never logged or stored.

Sending never raises and never blocks ``/predict``: ``send_async`` runs in a short-lived
thread and reports the outcome through a callback.
"""
from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional
from zoneinfo import ZoneInfo

import httpx

from .config import Settings

log = logging.getLogger("aquasense.alerts")

RESEND_URL = "https://api.resend.com/emails"
BREVO_URL = "https://api.brevo.com/v3/smtp/email"
SENT, FAILED, NOT_CONFIGURED = "sent", "failed", "not_configured"
PUMP_NO_EFFECT = "pump_no_effect"


@dataclass(frozen=True)
class AlertOutcome:
    status: str          # sent / failed / not_configured
    detail: str = ""


def parse_from(value: str) -> tuple[str, str]:
    """'AquaSense AI <alerts@example.com>' -> ('AquaSense AI', 'alerts@example.com')."""
    match = re.match(r"^\s*(.*?)\s*<([^<>]+)>\s*$", value)
    if match:
        return match.group(1) or "AquaSense AI", match.group(2).strip()
    return "AquaSense AI", value.strip()


class AlertSender:
    def __init__(self, settings: Settings, client: Optional[httpx.Client] = None, timeout: float = 10.0):
        self._s = settings
        self._client = client or httpx.Client(timeout=timeout)
        self._timeout = timeout

    @property
    def configured(self) -> bool:
        s = self._s
        return bool(s.email_api_key and s.alert_to_email and s.alert_from)

    def send(self, subject: str, text: str) -> AlertOutcome:
        """Blocking send. Never raises."""
        if not self.configured:
            return AlertOutcome(NOT_CONFIGURED, "EMAIL_API_KEY, ALERT_TO_EMAIL or ALERT_FROM is not set")
        provider = self._s.email_provider
        try:
            if provider == "resend":
                response = self._client.post(
                    RESEND_URL,
                    headers={"Authorization": f"Bearer {self._s.email_api_key}"},
                    json={"from": self._s.alert_from, "to": [self._s.alert_to_email],
                          "subject": subject, "text": text},
                    timeout=self._timeout,
                )
            elif provider == "brevo":
                name, address = parse_from(self._s.alert_from)
                response = self._client.post(
                    BREVO_URL,
                    headers={"api-key": self._s.email_api_key, "accept": "application/json"},
                    json={"sender": {"name": name, "email": address},
                          "to": [{"email": self._s.alert_to_email}],
                          "subject": subject, "textContent": text},
                    timeout=self._timeout,
                )
            else:
                return AlertOutcome(FAILED, f"unsupported EMAIL_PROVIDER {provider!r} (use resend or brevo)")
        except Exception as exc:
            return AlertOutcome(FAILED, f"{type(exc).__name__}: {exc}"[:300])
        if 200 <= response.status_code < 300:
            return AlertOutcome(SENT, f"{provider} HTTP {response.status_code}")
        return AlertOutcome(FAILED, f"{provider} HTTP {response.status_code}: {response.text[:200]}")

    def send_async(
        self, subject: str, text: str, on_done: Optional[Callable[[AlertOutcome], None]] = None
    ) -> threading.Thread:
        def work() -> None:
            outcome = self.send(subject, text)
            log.info("alert %r -> %s %s", subject, outcome.status, outcome.detail)
            if on_done is not None:
                try:
                    on_done(outcome)
                except Exception:
                    log.exception("alert callback failed")

        thread = threading.Thread(target=work, daemon=True, name="alert-sender")
        thread.start()
        return thread


def pump_no_effect_message(
    device: str, failures: int, moisture: float, ts: datetime, min_rise: float, window_seconds: int
) -> tuple[str, str]:
    """Subject and plain-text body of the ``pump_no_effect`` alert."""
    local = ts.astimezone(ZoneInfo("Asia/Dhaka")).strftime("%Y-%m-%d %H:%M (Asia/Dhaka)")
    subject = f"AquaSense AI: pump has no effect on {device}"
    text = (
        f"The pump of '{device}' ran {failures} times in a row without the soil getting wetter "
        f"(less than {min_rise:g} points of moisture within {window_seconds // 60} min).\n\n"
        f"Last moisture reading: {moisture:.0f} %\n"
        f"Time: {local}\n\n"
        "Please check: is the water tank empty? Is the pipe blocked or disconnected? "
        "Is the pump working? Is the soil sensor placed where the water arrives?\n\n"
        "(alert: pump_no_effect; next alert after the cooldown if the problem continues)"
    )
    return subject, text
