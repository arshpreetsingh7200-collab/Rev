"""
Recovery Orchestrator
=====================
The top-level coordinator that ties together:
  - PaymentRetryEngine     — smart retry scheduling
  - DunningManager         — communication sequences
  - ChurnRiskScorer        — risk assessment
  - NotificationDispatcher — delivery

Entry points:
  on_payment_failed()      — called by your webhook handler on a charge.failed event
  on_payment_succeeded()   — called on charge.succeeded (to close open recoveries)
  run_daily_tick()         — called daily by a scheduler (cron / Celery beat)
  score_churn_risk()       — on-demand risk scoring
  handle_card_updated()    — retry immediately after customer updates their card
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Callable, Optional

from engine.churn import ChurnRiskScore, ChurnRiskScorer
from engine.dunning import DunningConfig, DunningManager
from engine.retry import PaymentRetryEngine, RetrySchedule
from models.customer import Customer
from models.payment import FailureCode, Payment, PaymentStatus
from models.recovery import RecoveryAttempt, RecoveryStatus
from models.subscription import Subscription, SubscriptionStatus
from notifications.dispatcher import NotificationDispatcher
from notifications.templates import EmailTemplate, render_email

logger = logging.getLogger(__name__)


class RecoveryOrchestrator:
    """
    Stateless coordinator — bring your own storage by injecting lookup/save
    callables (or subclass and override the _load_* / _save_* methods).
    """

    def __init__(
        self,
        # Storage hooks (in-memory dicts by default for testing/demo)
        customers: Optional[dict[str, Customer]] = None,
        subscriptions: Optional[dict[str, Subscription]] = None,
        payments: Optional[dict[str, Payment]] = None,
        recoveries: Optional[dict[str, RecoveryAttempt]] = None,
        # Engine dependencies
        charge_fn: Optional[Callable[[Payment], bool]] = None,
        send_email_fn: Optional[Callable] = None,
        send_sms_fn: Optional[Callable] = None,
        dunning_config: Optional[DunningConfig] = None,
    ) -> None:
        self._customers: dict[str, Customer] = customers if customers is not None else {}
        self._subscriptions: dict[str, Subscription] = subscriptions if subscriptions is not None else {}
        self._payments: dict[str, Payment] = payments if payments is not None else {}
        self._recoveries: dict[str, RecoveryAttempt] = recoveries if recoveries is not None else {}

        dispatcher = NotificationDispatcher(send_email_fn, send_sms_fn)
        self.retry_engine = PaymentRetryEngine(charge_fn=charge_fn)
        self.dunning = DunningManager(dispatcher=dispatcher, config=dunning_config)
        self.churn_scorer = ChurnRiskScorer()
        self._dispatcher = dispatcher

    # ------------------------------------------------------------------
    # Event handlers (call from your webhook router)
    # ------------------------------------------------------------------

    def on_payment_failed(
        self,
        payment: Payment,
        failure_code: FailureCode = FailureCode.UNKNOWN,
        failure_message: str = "",
    ) -> RecoveryAttempt:
        """
        Handle a new payment failure event.
        Creates or updates a RecoveryAttempt and schedules the first retry.
        """
        payment.failure_code = failure_code
        payment.failure_message = failure_message

        subscription = self._subscriptions[payment.subscription_id]
        customer = self._customers[payment.customer_id]

        schedule = self.retry_engine.handle_new_failure(payment, subscription)
        self._payments[payment.id] = payment
        self._subscriptions[subscription.id] = subscription

        recovery = self._get_or_create_recovery(payment)
        customer.in_dunning = True
        self._customers[customer.id] = customer

        logger.info(
            "Payment failure recorded: payment=%s code=%s retryable=%s next=%s",
            payment.id,
            failure_code,
            schedule.should_retry,
            schedule.next_retry_at,
        )

        # Proactive churn scoring
        risk = self.churn_scorer.score(customer, subscription)
        logger.info(
            "Churn risk after failure: customer=%s score=%.2f level=%s",
            customer.id,
            risk.score,
            risk.level.value,
        )
        if not schedule.should_retry:
            # Trigger first dunning step immediately
            self.dunning.tick(recovery, customer, subscription, payment)

        return recovery

    def on_payment_succeeded(self, payment: Payment) -> None:
        """
        Handle a successful payment (original or retried).
        Closes any open recovery attempt and notifies the customer.
        """
        subscription = self._subscriptions[payment.subscription_id]
        customer = self._customers[payment.customer_id]

        payment.status = PaymentStatus.SUCCESS
        payment.processed_at = datetime.utcnow()
        subscription.consecutive_failures = 0
        subscription.status = SubscriptionStatus.ACTIVE
        subscription.past_due_since = None
        customer.in_dunning = False

        self._payments[payment.id] = payment
        self._subscriptions[subscription.id] = subscription
        self._customers[customer.id] = customer

        # Close recovery
        recovery = self._find_open_recovery(payment.id)
        if recovery:
            recovery.mark_recovered(payment.amount_cents)
            self._recoveries[recovery.id] = recovery

        # Send success notification
        subject, body = render_email(
            EmailTemplate.PAYMENT_RECOVERED,
            customer_name=customer.name,
            plan_name=subscription.plan_name,
            amount_dollars=payment.amount_cents / 100,
            update_url="",
        )
        self._dispatcher.send_email(customer.email, subject, body)
        logger.info("Recovery closed for payment=%s customer=%s", payment.id, customer.id)

    def handle_card_updated(self, customer_id: str) -> list[bool]:
        """
        Customer updated their payment method — retry all pending failed
        payments for that customer immediately.
        Returns a list of success booleans per payment.
        """
        results: list[bool] = []
        for payment in self._payments.values():
            if (
                payment.customer_id == customer_id
                and payment.status == PaymentStatus.FAILED
                and payment.requires_card_update
            ):
                subscription = self._subscriptions[payment.subscription_id]
                # Clear the card-related failure code so retry is allowed
                payment.failure_code = FailureCode.UNKNOWN
                success = self.retry_engine.execute_retry(payment, subscription)
                self._payments[payment.id] = payment
                self._subscriptions[subscription.id] = subscription
                if success:
                    self.on_payment_succeeded(payment)
                results.append(success)
        return results

    # ------------------------------------------------------------------
    # Scheduler entry point  (call once per day)
    # ------------------------------------------------------------------

    def run_daily_tick(self) -> dict[str, int]:
        """
        Process all active recovery attempts:
          1. Execute any due retries
          2. Advance dunning steps
          3. Check for expiring cards (proactive prevention)

        Returns a summary dict of actions taken.
        """
        summary = {
            "retries_executed": 0,
            "retries_succeeded": 0,
            "dunning_steps_sent": 0,
            "card_expiry_warnings": 0,
        }
        now = datetime.utcnow()

        # --- Retry due payments ---
        for payment in list(self._payments.values()):
            if (
                payment.status == PaymentStatus.FAILED
                and payment.next_retry_at
                and payment.next_retry_at <= now
                and payment.is_retryable
            ):
                subscription = self._subscriptions[payment.subscription_id]
                success = self.retry_engine.execute_retry(payment, subscription)
                summary["retries_executed"] += 1
                self._payments[payment.id] = payment
                self._subscriptions[subscription.id] = subscription
                if success:
                    self.on_payment_succeeded(payment)
                    summary["retries_succeeded"] += 1
                else:
                    # Reschedule
                    new_schedule = self.retry_engine.schedule_retry(payment)
                    payment.next_retry_at = new_schedule.next_retry_at

        # --- Advance dunning for open recoveries ---
        for recovery in list(self._recoveries.values()):
            if recovery.status not in (RecoveryStatus.IN_PROGRESS, RecoveryStatus.SCHEDULED):
                continue
            payment = self._payments.get(recovery.payment_id)
            subscription = self._subscriptions.get(recovery.subscription_id)
            customer = self._customers.get(recovery.customer_id)
            if not all([payment, subscription, customer]):
                continue
            step = self.dunning.tick(recovery, customer, subscription, payment)
            if step:
                summary["dunning_steps_sent"] += 1
            self._recoveries[recovery.id] = recovery

        # --- Proactive card-expiry warnings ---
        for customer in self._customers.values():
            if customer.card_is_expiring_soon and not customer.in_dunning:
                for sub in self._subscriptions.values():
                    if (
                        sub.customer_id == customer.id
                        and sub.status == SubscriptionStatus.ACTIVE
                    ):
                        self.dunning.send_card_expiry_warning(customer, sub)
                        summary["card_expiry_warnings"] += 1
                        break

        logger.info("Daily tick complete: %s", summary)
        return summary

    # ------------------------------------------------------------------
    # On-demand scoring
    # ------------------------------------------------------------------

    def score_churn_risk(
        self, customer_id: str, subscription_id: str
    ) -> Optional[ChurnRiskScore]:
        customer = self._customers.get(customer_id)
        subscription = self._subscriptions.get(subscription_id)
        if not customer or not subscription:
            return None
        return self.churn_scorer.score(customer, subscription)

    def get_recovery_summary(self) -> dict:
        """Dashboard-level aggregate metrics."""
        total = len(self._recoveries)
        recovered = sum(
            1 for r in self._recoveries.values() if r.status == RecoveryStatus.RECOVERED
        )
        abandoned = sum(
            1 for r in self._recoveries.values() if r.status == RecoveryStatus.ABANDONED
        )
        in_progress = sum(
            1 for r in self._recoveries.values()
            if r.status in (RecoveryStatus.IN_PROGRESS, RecoveryStatus.SCHEDULED)
        )
        revenue_recovered = sum(
            r.amount_recovered_cents for r in self._recoveries.values()
        ) / 100

        return {
            "total_recoveries": total,
            "recovered": recovered,
            "abandoned": abandoned,
            "in_progress": in_progress,
            "recovery_rate_pct": round(recovered / total * 100, 1) if total else 0,
            "revenue_recovered_dollars": revenue_recovered,
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_or_create_recovery(self, payment: Payment) -> RecoveryAttempt:
        existing = self._find_open_recovery(payment.id)
        if existing:
            return existing
        recovery = RecoveryAttempt(
            id=str(uuid.uuid4()),
            payment_id=payment.id,
            subscription_id=payment.subscription_id,
            customer_id=payment.customer_id,
            status=RecoveryStatus.IN_PROGRESS,
        )
        self._recoveries[recovery.id] = recovery
        return recovery

    def _find_open_recovery(self, payment_id: str) -> Optional[RecoveryAttempt]:
        for r in self._recoveries.values():
            if r.payment_id == payment_id and r.status in (
                RecoveryStatus.IN_PROGRESS,
                RecoveryStatus.SCHEDULED,
            ):
                return r
        return None
