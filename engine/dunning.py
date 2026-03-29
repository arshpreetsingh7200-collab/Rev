"""
Dunning Campaign Manager
========================
Drives the multi-step communication sequence for past-due subscriptions.

Timeline (configurable):
  Day  1 — soft_reminder
  Day  3 — card_update_request  (if failure code requires card update)
  Day  7 — urgent_notice
  Day 14 — final_warning
  Day 21 — cancellation_notice  → subscription cancelled
  Day 28 — win_back_offer       → offer discount to reactivate
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional

from models.customer import Customer
from models.payment import Payment, CARD_UPDATE_CODES
from models.recovery import DunningStep, RecoveryAttempt, RecoveryStatus
from models.subscription import Subscription, SubscriptionStatus
from notifications.dispatcher import NotificationDispatcher, NotificationResult
from notifications.templates import EmailTemplate, render_email

logger = logging.getLogger(__name__)


@dataclass
class DunningConfig:
    soft_reminder_day: int = 1
    card_update_day: int = 3
    urgent_notice_day: int = 7
    final_warning_day: int = 14
    cancellation_day: int = 21
    win_back_day: int = 28
    win_back_discount_pct: int = 20
    update_url_template: str = "https://billing.example.com/update?customer={customer_id}"

    def update_url(self, customer_id: str) -> str:
        return self.update_url_template.format(customer_id=customer_id)


class DunningManager:
    """
    Evaluates a recovery attempt and fires the appropriate dunning action
    based on how many days the subscription has been past-due.
    """

    def __init__(
        self,
        dispatcher: Optional[NotificationDispatcher] = None,
        config: Optional[DunningConfig] = None,
        cancel_subscription_fn: Optional[Callable[[Subscription], None]] = None,
    ) -> None:
        self.dispatcher = dispatcher or NotificationDispatcher()
        self.config = config or DunningConfig()
        self._cancel_subscription = cancel_subscription_fn or self._noop_cancel

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def tick(
        self,
        recovery: RecoveryAttempt,
        customer: Customer,
        subscription: Subscription,
        payment: Payment,
    ) -> Optional[DunningStep]:
        """
        Called periodically (e.g., once per day) for each active recovery attempt.
        Returns the DunningStep that was executed, or None if no action was taken.
        """
        if recovery.status in (RecoveryStatus.RECOVERED, RecoveryStatus.ABANDONED):
            return None

        days = subscription.days_past_due
        step = self._determine_step(days, payment)

        if step is None or step == recovery.dunning_step:
            return None  # nothing new to send

        logger.info(
            "Dunning step=%s for sub=%s (day %d past due)",
            step.value,
            subscription.id,
            days,
        )
        self._execute_step(step, recovery, customer, subscription, payment)
        recovery.dunning_step = step
        recovery.last_action_at = datetime.utcnow()
        return step

    def send_card_expiry_warning(
        self, customer: Customer, subscription: Subscription
    ) -> NotificationResult:
        """Proactive notification before card expiry causes a failure."""
        subject, body = render_email(
            EmailTemplate.CARD_EXPIRING_SOON,
            customer_name=customer.name,
            plan_name=subscription.plan_name,
            amount_dollars=subscription.amount_dollars,
            update_url=self.config.update_url(customer.id),
        )
        result = self.dispatcher.send_email(customer.email, subject, body)
        logger.info("Card-expiry warning sent to %s", customer.email)
        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _determine_step(
        self, days_past_due: int, payment: Payment
    ) -> Optional[DunningStep]:
        cfg = self.config
        requires_card_update = payment.failure_code in CARD_UPDATE_CODES

        if days_past_due >= cfg.win_back_day:
            return DunningStep.WIN_BACK_OFFER
        if days_past_due >= cfg.cancellation_day:
            return DunningStep.CANCELLATION_NOTICE
        if days_past_due >= cfg.final_warning_day:
            return DunningStep.FINAL_WARNING
        if days_past_due >= cfg.urgent_notice_day:
            return DunningStep.URGENT_NOTICE
        if days_past_due >= cfg.card_update_day and requires_card_update:
            return DunningStep.CARD_UPDATE_REQUEST
        if days_past_due >= cfg.soft_reminder_day:
            return DunningStep.SOFT_REMINDER
        return None

    def _execute_step(
        self,
        step: DunningStep,
        recovery: RecoveryAttempt,
        customer: Customer,
        subscription: Subscription,
        payment: Payment,
    ) -> None:
        cfg = self.config
        url = cfg.update_url(customer.id)
        days_until_cancel = max(0, cfg.cancellation_day - subscription.days_past_due)

        template_map: dict[DunningStep, EmailTemplate] = {
            DunningStep.SOFT_REMINDER: EmailTemplate.SOFT_REMINDER,
            DunningStep.CARD_UPDATE_REQUEST: EmailTemplate.CARD_UPDATE_REQUEST,
            DunningStep.URGENT_NOTICE: EmailTemplate.URGENT_NOTICE,
            DunningStep.FINAL_WARNING: EmailTemplate.FINAL_WARNING,
            DunningStep.CANCELLATION_NOTICE: EmailTemplate.CANCELLATION_NOTICE,
            DunningStep.WIN_BACK_OFFER: EmailTemplate.WIN_BACK_OFFER,
        }

        template = template_map[step]
        subject, body = render_email(
            template,
            customer_name=customer.name,
            plan_name=subscription.plan_name,
            amount_dollars=subscription.amount_dollars,
            update_url=url,
            days_until_cancel=days_until_cancel,
            discount_percent=cfg.win_back_discount_pct,
        )
        result = self.dispatcher.send_email(customer.email, subject, body)
        if result.success:
            recovery.emails_sent += 1

        # Side effects for specific steps
        if step == DunningStep.CANCELLATION_NOTICE:
            self._cancel_subscription(subscription)
            recovery.status = RecoveryStatus.ABANDONED

        if step == DunningStep.WIN_BACK_OFFER:
            recovery.offer_sent = True
            recovery.discount_percent = cfg.win_back_discount_pct

    @staticmethod
    def _noop_cancel(subscription: Subscription) -> None:
        subscription.status = SubscriptionStatus.CANCELLED
        subscription.cancelled_at = datetime.utcnow()
        logger.info("Subscription %s cancelled (noop handler)", subscription.id)
