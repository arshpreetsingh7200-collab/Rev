"""Tests for the PaymentRetryEngine."""
from __future__ import annotations

import pytest
from datetime import datetime

from engine.retry import PaymentRetryEngine
from models.payment import FailureCode, Payment, PaymentStatus
from models.subscription import Subscription, SubscriptionStatus
from tests.fixtures import make_customer, make_payment, make_subscription


class TestRetryScheduling:
    def setup_method(self):
        self.engine = PaymentRetryEngine(max_attempts=4)

    def test_retryable_failure_produces_schedule(self):
        payment = make_payment(failure_code=FailureCode.INSUFFICIENT_FUNDS)
        schedule = self.engine.schedule_retry(payment)
        assert schedule.should_retry is True
        assert schedule.next_retry_at is not None
        assert schedule.next_retry_at > datetime.utcnow()

    def test_do_not_retry_fraudulent(self):
        payment = make_payment(failure_code=FailureCode.FRAUDULENT)
        schedule = self.engine.schedule_retry(payment)
        assert schedule.should_retry is False
        assert schedule.hard_blocked is True

    def test_card_expired_requires_update(self):
        payment = make_payment(failure_code=FailureCode.CARD_EXPIRED)
        schedule = self.engine.schedule_retry(payment)
        assert schedule.should_retry is False
        assert schedule.requires_card_update is True

    def test_max_attempts_stops_retry(self):
        payment = make_payment(failure_code=FailureCode.INSUFFICIENT_FUNDS, attempt_count=4)
        schedule = self.engine.schedule_retry(payment)
        assert schedule.should_retry is False

    def test_non_failed_payment_not_scheduled(self):
        payment = make_payment(status=PaymentStatus.SUCCESS)
        schedule = self.engine.schedule_retry(payment)
        assert schedule.should_retry is False

    def test_handle_new_failure_sets_past_due(self):
        payment = make_payment(status=PaymentStatus.PENDING, failure_code=FailureCode.DO_NOT_HONOR)
        payment.status = PaymentStatus.FAILED
        sub = make_subscription(status=SubscriptionStatus.ACTIVE)
        schedule = self.engine.handle_new_failure(payment, sub)
        assert sub.status == SubscriptionStatus.PAST_DUE
        assert sub.consecutive_failures == 1
        assert sub.past_due_since is not None

    def test_payday_schedule_used_for_insufficient_funds(self):
        from engine.retry import PAYDAY_RETRY_HOURS, DEFAULT_RETRY_HOURS
        payment = make_payment(failure_code=FailureCode.INSUFFICIENT_FUNDS, attempt_count=1)
        delay = self.engine._delay_hours(payment)
        assert delay == PAYDAY_RETRY_HOURS[1]

    def test_default_schedule_used_for_generic_failures(self):
        from engine.retry import DEFAULT_RETRY_HOURS
        payment = make_payment(failure_code=FailureCode.DO_NOT_HONOR, attempt_count=1)
        delay = self.engine._delay_hours(payment)
        assert delay == DEFAULT_RETRY_HOURS[1]


class TestRetryExecution:
    def test_successful_retry_resets_subscription(self):
        engine = PaymentRetryEngine(charge_fn=lambda p: True)
        payment = make_payment(status=PaymentStatus.FAILED)
        sub = make_subscription(status=SubscriptionStatus.PAST_DUE)
        sub.consecutive_failures = 2

        success = engine.execute_retry(payment, sub)

        assert success is True
        assert payment.status == PaymentStatus.SUCCESS
        assert sub.status == SubscriptionStatus.ACTIVE
        assert sub.consecutive_failures == 0
        assert sub.past_due_since is None

    def test_failed_retry_increments_counter(self):
        engine = PaymentRetryEngine(charge_fn=lambda p: False)
        payment = make_payment(status=PaymentStatus.FAILED, attempt_count=1)
        sub = make_subscription()

        success = engine.execute_retry(payment, sub)

        assert success is False
        assert payment.attempt_count == 2
        assert sub.consecutive_failures == 1

    def test_non_retriable_state_rejected(self):
        engine = PaymentRetryEngine(charge_fn=lambda p: True)
        payment = make_payment(status=PaymentStatus.SUCCESS)
        sub = make_subscription()

        success = engine.execute_retry(payment, sub)
        assert success is False
