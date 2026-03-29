"""
Payment Retry Engine
====================
Smart retry scheduling with:
  - Failure-code-aware routing (retryable vs. hard-block)
  - Optimal retry windows based on historical recovery data
  - Exponential back-off with jitter to avoid thundering-herd
  - Per-customer attempt caps and cool-off periods
"""
from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Optional

from models.payment import (
    FailureCode,
    Payment,
    PaymentStatus,
    RETRYABLE_CODES,
    CARD_UPDATE_CODES,
    DO_NOT_RETRY_CODES,
)
from models.subscription import Subscription, SubscriptionStatus

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Retry schedule per attempt number (hours until next attempt)
# Derived from industry studies on optimal recovery windows.
# ---------------------------------------------------------------------------
DEFAULT_RETRY_HOURS: dict[int, int] = {
    1: 1,    # Attempt 2: 1 hour after initial failure (transient errors clear fast)
    2: 24,   # Attempt 3: next day
    3: 72,   # Attempt 4: 3 days later (aligns with payroll cycles)
    4: 168,  # Attempt 5: 7 days later (monthly budget reset)
}

# For insufficient-funds specifically, align with common payday cycles
PAYDAY_RETRY_HOURS: dict[int, int] = {
    1: 24,
    2: 72,
    3: 168,
    4: 336,  # 14 days
}


@dataclass
class RetrySchedule:
    payment_id: str
    should_retry: bool
    next_retry_at: Optional[datetime]
    reason: str
    requires_card_update: bool = False
    hard_blocked: bool = False

    def to_dict(self) -> dict:
        return {
            "payment_id": self.payment_id,
            "should_retry": self.should_retry,
            "next_retry_at": self.next_retry_at.isoformat() if self.next_retry_at else None,
            "reason": self.reason,
            "requires_card_update": self.requires_card_update,
            "hard_blocked": self.hard_blocked,
        }


class PaymentRetryEngine:
    """
    Determines whether and when a failed payment should be retried.

    Inject a `charge_fn` callable to wire up your actual payment processor
    (Stripe, Braintree, Adyen, etc.).
    """

    def __init__(
        self,
        charge_fn: Optional[Callable[[Payment], bool]] = None,
        max_attempts: int = 4,
        jitter_minutes: int = 30,
    ) -> None:
        self._charge = charge_fn or self._noop_charge
        self.max_attempts = max_attempts
        self.jitter_minutes = jitter_minutes

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def schedule_retry(self, payment: Payment) -> RetrySchedule:
        """Compute the next retry schedule for a failed payment."""
        if payment.status != PaymentStatus.FAILED:
            return RetrySchedule(
                payment_id=payment.id,
                should_retry=False,
                next_retry_at=None,
                reason="Payment is not in failed state",
            )

        if payment.failure_code in DO_NOT_RETRY_CODES:
            logger.warning(
                "Payment %s hard-blocked (code=%s). No retry.",
                payment.id,
                payment.failure_code,
            )
            return RetrySchedule(
                payment_id=payment.id,
                should_retry=False,
                next_retry_at=None,
                reason=f"Hard-blocked failure code: {payment.failure_code}",
                hard_blocked=True,
            )

        if payment.failure_code in CARD_UPDATE_CODES:
            return RetrySchedule(
                payment_id=payment.id,
                should_retry=False,
                next_retry_at=None,
                reason="Card update required before retry",
                requires_card_update=True,
            )

        if payment.attempt_count >= self.max_attempts:
            return RetrySchedule(
                payment_id=payment.id,
                should_retry=False,
                next_retry_at=None,
                reason=f"Max retry attempts reached ({self.max_attempts})",
            )

        delay_hours = self._delay_hours(payment)
        jitter = timedelta(minutes=random.randint(0, self.jitter_minutes))
        next_retry = datetime.utcnow() + timedelta(hours=delay_hours) + jitter

        logger.info(
            "Scheduled retry for payment %s: attempt %d at %s",
            payment.id,
            payment.attempt_count + 1,
            next_retry.isoformat(),
        )
        return RetrySchedule(
            payment_id=payment.id,
            should_retry=True,
            next_retry_at=next_retry,
            reason=f"Retry #{payment.attempt_count + 1} after {delay_hours}h delay",
        )

    def execute_retry(self, payment: Payment, subscription: Subscription) -> bool:
        """
        Execute a scheduled retry attempt.
        Returns True if the payment succeeded.
        """
        if payment.status not in (PaymentStatus.FAILED, PaymentStatus.RETRYING):
            logger.warning("Payment %s is not in a retriable state.", payment.id)
            return False

        payment.attempt_count += 1
        payment.status = PaymentStatus.RETRYING
        logger.info(
            "Executing retry #%d for payment %s (sub=%s, $%.2f)",
            payment.attempt_count,
            payment.id,
            subscription.id,
            payment.amount_cents / 100,
        )

        success = self._charge(payment)

        if success:
            payment.status = PaymentStatus.SUCCESS
            payment.processed_at = datetime.utcnow()
            payment.next_retry_at = None
            subscription.consecutive_failures = 0
            subscription.total_successful_payments += 1
            subscription.lifetime_value_cents += payment.amount_cents
            if subscription.status == SubscriptionStatus.PAST_DUE:
                subscription.status = SubscriptionStatus.ACTIVE
                subscription.past_due_since = None
            logger.info("Payment %s recovered on attempt #%d.", payment.id, payment.attempt_count)
        else:
            payment.status = PaymentStatus.FAILED
            subscription.consecutive_failures += 1
            logger.info("Retry #%d failed for payment %s.", payment.attempt_count, payment.id)

        return success

    def handle_new_failure(
        self, payment: Payment, subscription: Subscription
    ) -> RetrySchedule:
        """
        Called immediately when a new payment failure is detected.
        Updates subscription state and returns a retry schedule.
        """
        payment.status = PaymentStatus.FAILED
        subscription.consecutive_failures += 1
        if subscription.status == SubscriptionStatus.ACTIVE:
            subscription.status = SubscriptionStatus.PAST_DUE
            subscription.past_due_since = datetime.utcnow()

        schedule = self.schedule_retry(payment)
        payment.next_retry_at = schedule.next_retry_at
        return schedule

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _delay_hours(self, payment: Payment) -> int:
        table = (
            PAYDAY_RETRY_HOURS
            if payment.failure_code == FailureCode.INSUFFICIENT_FUNDS
            else DEFAULT_RETRY_HOURS
        )
        # attempt_count is already incremented for the failed attempt
        return table.get(payment.attempt_count, 168)

    @staticmethod
    def _noop_charge(payment: Payment) -> bool:  # pragma: no cover
        """Placeholder — replace with real processor call."""
        logger.debug("No-op charge called for payment %s", payment.id)
        return False
