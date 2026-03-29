"""
Notification Dispatcher
=======================
Pluggable notification layer. Wire up real providers by injecting
`send_email_fn` and `send_sms_fn` callables.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional

logger = logging.getLogger(__name__)


class NotificationChannel(str, Enum):
    EMAIL = "email"
    SMS = "sms"
    WEBHOOK = "webhook"


@dataclass
class NotificationResult:
    channel: NotificationChannel
    recipient: str
    subject: str
    success: bool
    provider_id: Optional[str] = None
    error: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "channel": self.channel.value,
            "recipient": self.recipient,
            "subject": self.subject,
            "success": self.success,
            "provider_id": self.provider_id,
            "error": self.error,
        }


class NotificationDispatcher:
    """
    Sends emails and SMS messages for recovery workflows.

    Replace the noop stubs by passing real callables:

        dispatcher = NotificationDispatcher(
            send_email_fn=sendgrid_send,
            send_sms_fn=twilio_send,
        )
    """

    def __init__(
        self,
        send_email_fn: Optional[Callable[[str, str, str, str], str]] = None,
        send_sms_fn: Optional[Callable[[str, str], str]] = None,
    ) -> None:
        # Signatures:
        #   send_email_fn(to, subject, html_body, from_addr) -> message_id
        #   send_sms_fn(to_phone, body) -> message_sid
        self._send_email = send_email_fn or self._log_email
        self._send_sms = send_sms_fn or self._log_sms

    def send_email(
        self,
        to: str,
        subject: str,
        html_body: str,
        from_addr: str = "billing@example.com",
    ) -> NotificationResult:
        try:
            provider_id = self._send_email(to, subject, html_body, from_addr)
            logger.info("Email sent to %s | subject=%s | id=%s", to, subject, provider_id)
            return NotificationResult(
                channel=NotificationChannel.EMAIL,
                recipient=to,
                subject=subject,
                success=True,
                provider_id=provider_id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("Failed to send email to %s: %s", to, exc)
            return NotificationResult(
                channel=NotificationChannel.EMAIL,
                recipient=to,
                subject=subject,
                success=False,
                error=str(exc),
            )

    def send_sms(self, to_phone: str, body: str) -> NotificationResult:
        try:
            provider_id = self._send_sms(to_phone, body)
            logger.info("SMS sent to %s | id=%s", to_phone, provider_id)
            return NotificationResult(
                channel=NotificationChannel.SMS,
                recipient=to_phone,
                subject="SMS",
                success=True,
                provider_id=provider_id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("Failed to send SMS to %s: %s", to_phone, exc)
            return NotificationResult(
                channel=NotificationChannel.SMS,
                recipient=to_phone,
                subject="SMS",
                success=False,
                error=str(exc),
            )

    # ------------------------------------------------------------------
    # No-op stubs (log only)
    # ------------------------------------------------------------------

    @staticmethod
    def _log_email(to: str, subject: str, html_body: str, from_addr: str) -> str:
        logger.debug("[NOOP EMAIL] To=%s | From=%s | Subject=%s", to, from_addr, subject)
        return "noop-email-id"

    @staticmethod
    def _log_sms(to_phone: str, body: str) -> str:
        logger.debug("[NOOP SMS] To=%s | Body=%s", to_phone, body[:80])
        return "noop-sms-id"
