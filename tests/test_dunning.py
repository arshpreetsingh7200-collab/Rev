"""Tests for the DunningManager."""
from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest

from engine.dunning import DunningConfig, DunningManager
from models.payment import FailureCode
from models.recovery import DunningStep, RecoveryAttempt, RecoveryStatus
from models.subscription import SubscriptionStatus
from notifications.dispatcher import NotificationDispatcher
from tests.fixtures import make_customer, make_payment, make_subscription


def _make_recovery(payment_id: str = "pay_1", sub_id: str = "sub_1", cust_id: str = "cust_1") -> RecoveryAttempt:
    return RecoveryAttempt(
        id="rec_1",
        payment_id=payment_id,
        subscription_id=sub_id,
        customer_id=cust_id,
        status=RecoveryStatus.IN_PROGRESS,
    )


class TestDunningTick:
    def setup_method(self):
        self.sent: list[tuple] = []

        def mock_email(to, subject, body, from_addr):
            self.sent.append((to, subject))
            return "msg-1"

        dispatcher = NotificationDispatcher(send_email_fn=mock_email)
        self.mgr = DunningManager(dispatcher=dispatcher)

    def test_soft_reminder_on_day_1(self):
        sub = make_subscription()
        sub.status = SubscriptionStatus.PAST_DUE
        sub.past_due_since = datetime.utcnow() - timedelta(days=1)

        recovery = _make_recovery()
        customer = make_customer()
        payment = make_payment()

        step = self.mgr.tick(recovery, customer, sub, payment)

        assert step == DunningStep.SOFT_REMINDER
        assert recovery.dunning_step == DunningStep.SOFT_REMINDER
        assert len(self.sent) == 1

    def test_no_duplicate_step(self):
        sub = make_subscription()
        sub.past_due_since = datetime.utcnow() - timedelta(days=1)
        recovery = _make_recovery()
        recovery.dunning_step = DunningStep.SOFT_REMINDER
        customer = make_customer()
        payment = make_payment()

        step = self.mgr.tick(recovery, customer, sub, payment)
        assert step is None
        assert len(self.sent) == 0

    def test_card_update_step_for_expired_card(self):
        sub = make_subscription()
        sub.past_due_since = datetime.utcnow() - timedelta(days=3)
        recovery = _make_recovery()
        customer = make_customer()
        payment = make_payment(failure_code=FailureCode.CARD_EXPIRED)

        step = self.mgr.tick(recovery, customer, sub, payment)
        assert step == DunningStep.CARD_UPDATE_REQUEST

    def test_cancellation_notice_cancels_subscription(self):
        sub = make_subscription()
        sub.past_due_since = datetime.utcnow() - timedelta(days=21)
        recovery = _make_recovery()
        recovery.dunning_step = DunningStep.FINAL_WARNING
        customer = make_customer()
        payment = make_payment()

        step = self.mgr.tick(recovery, customer, sub, payment)

        assert step == DunningStep.CANCELLATION_NOTICE
        assert sub.status == SubscriptionStatus.CANCELLED
        assert recovery.status == RecoveryStatus.ABANDONED

    def test_win_back_offer_sets_discount(self):
        sub = make_subscription()
        sub.past_due_since = datetime.utcnow() - timedelta(days=28)
        sub.status = SubscriptionStatus.CANCELLED
        recovery = _make_recovery()
        recovery.dunning_step = DunningStep.CANCELLATION_NOTICE
        recovery.status = RecoveryStatus.IN_PROGRESS
        customer = make_customer()
        payment = make_payment()

        step = self.mgr.tick(recovery, customer, sub, payment)

        assert step == DunningStep.WIN_BACK_OFFER
        assert recovery.offer_sent is True
        assert recovery.discount_percent > 0

    def test_no_action_on_recovered_recovery(self):
        sub = make_subscription()
        recovery = _make_recovery()
        recovery.status = RecoveryStatus.RECOVERED
        customer = make_customer()
        payment = make_payment()

        step = self.mgr.tick(recovery, customer, sub, payment)
        assert step is None
        assert len(self.sent) == 0


class TestCardExpiryWarning:
    def test_sends_email(self):
        sent = []

        def mock_email(to, subject, body, from_addr):
            sent.append((to, subject))
            return "msg-1"

        mgr = DunningManager(dispatcher=NotificationDispatcher(send_email_fn=mock_email))
        customer = make_customer()
        sub = make_subscription()

        result = mgr.send_card_expiry_warning(customer, sub)
        assert result.success is True
        assert len(sent) == 1
