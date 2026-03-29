"""Integration tests for the RecoveryOrchestrator."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from engine.orchestrator import RecoveryOrchestrator
from models.payment import FailureCode, PaymentStatus
from models.recovery import RecoveryStatus
from models.subscription import SubscriptionStatus
from tests.fixtures import make_customer, make_payment, make_subscription


def _make_orch(charge_succeeds: bool = False) -> RecoveryOrchestrator:
    customer = make_customer()
    sub = make_subscription()
    orch = RecoveryOrchestrator(
        customers={customer.id: customer},
        subscriptions={sub.id: sub},
        charge_fn=lambda p: charge_succeeds,
    )
    return orch


class TestPaymentFailedEvent:
    def test_creates_recovery_attempt(self):
        orch = _make_orch()
        payment = make_payment(status=PaymentStatus.FAILED)
        orch._payments[payment.id] = payment

        recovery = orch.on_payment_failed(payment, FailureCode.INSUFFICIENT_FUNDS)

        assert recovery is not None
        assert recovery.customer_id == payment.customer_id
        assert recovery.status == RecoveryStatus.IN_PROGRESS

    def test_marks_subscription_past_due(self):
        orch = _make_orch()
        payment = make_payment(status=PaymentStatus.FAILED)
        orch._payments[payment.id] = payment

        orch.on_payment_failed(payment, FailureCode.DO_NOT_HONOR)

        sub = orch._subscriptions["sub_1"]
        assert sub.status == SubscriptionStatus.PAST_DUE

    def test_customer_flagged_in_dunning(self):
        orch = _make_orch()
        payment = make_payment(status=PaymentStatus.FAILED)
        orch._payments[payment.id] = payment

        orch.on_payment_failed(payment, FailureCode.INSUFFICIENT_FUNDS)
        assert orch._customers["cust_1"].in_dunning is True

    def test_hard_block_does_not_schedule_retry(self):
        orch = _make_orch()
        payment = make_payment(status=PaymentStatus.FAILED)
        orch._payments[payment.id] = payment

        orch.on_payment_failed(payment, FailureCode.FRAUDULENT)
        assert payment.next_retry_at is None


class TestPaymentSucceededEvent:
    def test_closes_recovery(self):
        orch = _make_orch()
        payment = make_payment(status=PaymentStatus.FAILED)
        orch._payments[payment.id] = payment
        recovery = orch.on_payment_failed(payment, FailureCode.INSUFFICIENT_FUNDS)

        payment.status = PaymentStatus.FAILED  # reset for succeeded call
        orch.on_payment_succeeded(payment)

        assert orch._recoveries[recovery.id].status == RecoveryStatus.RECOVERED

    def test_subscription_reactivated(self):
        orch = _make_orch()
        payment = make_payment(status=PaymentStatus.FAILED)
        orch._payments[payment.id] = payment
        orch.on_payment_failed(payment, FailureCode.INSUFFICIENT_FUNDS)

        orch.on_payment_succeeded(payment)

        sub = orch._subscriptions["sub_1"]
        assert sub.status == SubscriptionStatus.ACTIVE
        assert sub.past_due_since is None


class TestCardUpdated:
    def test_retries_card_update_payments(self):
        orch = RecoveryOrchestrator(
            customers={"cust_1": make_customer()},
            subscriptions={"sub_1": make_subscription()},
            charge_fn=lambda p: True,
        )
        payment = make_payment(failure_code=FailureCode.CARD_EXPIRED, status=PaymentStatus.FAILED)
        orch._payments[payment.id] = payment

        results = orch.handle_card_updated("cust_1")
        assert len(results) == 1
        assert results[0] is True

    def test_no_retries_if_no_failed_payments(self):
        orch = _make_orch()
        results = orch.handle_card_updated("cust_1")
        assert results == []


class TestDailyTick:
    def test_tick_executes_due_retries(self):
        call_count = {"n": 0}

        def charge(p):
            call_count["n"] += 1
            return True

        orch = RecoveryOrchestrator(
            customers={"cust_1": make_customer()},
            subscriptions={"sub_1": make_subscription()},
            charge_fn=charge,
        )
        payment = make_payment(status=PaymentStatus.FAILED, failure_code=FailureCode.DO_NOT_HONOR)
        # Set retry due in the past
        payment.next_retry_at = datetime.utcnow() - timedelta(minutes=1)
        orch._payments[payment.id] = payment

        summary = orch.run_daily_tick()

        assert summary["retries_executed"] >= 1
        assert call_count["n"] >= 1


class TestRecoverySummary:
    def test_summary_counts(self):
        orch = _make_orch()
        payment = make_payment(status=PaymentStatus.FAILED)
        orch._payments[payment.id] = payment
        orch.on_payment_failed(payment, FailureCode.INSUFFICIENT_FUNDS)

        summary = orch.get_recovery_summary()
        assert summary["total_recoveries"] == 1
        assert summary["in_progress"] == 1
        assert summary["recovered"] == 0


class TestChurnScoring:
    def test_returns_score_for_valid_customer(self):
        orch = _make_orch()
        result = orch.score_churn_risk("cust_1", "sub_1")
        assert result is not None
        assert 0.0 <= result.score <= 1.0

    def test_returns_none_for_missing_customer(self):
        orch = _make_orch()
        result = orch.score_churn_risk("nonexistent", "sub_1")
        assert result is None
