"""Shared test fixtures."""
from __future__ import annotations

from datetime import datetime, timedelta

from models.customer import Customer
from models.payment import FailureCode, Payment, PaymentStatus
from models.subscription import Subscription, SubscriptionStatus


def make_customer(
    customer_id: str = "cust_1",
    email: str = "alice@example.com",
    name: str = "Alice Smith",
    feature_usage_score: float = 0.8,
    nps_score: int = 9,
) -> Customer:
    return Customer(
        id=customer_id,
        email=email,
        name=name,
        payment_method_valid=True,
        feature_usage_score=feature_usage_score,
        nps_score=nps_score,
        last_login_at=datetime.utcnow() - timedelta(days=3),
    )


def make_subscription(
    sub_id: str = "sub_1",
    customer_id: str = "cust_1",
    amount_cents: int = 2999,
    status: SubscriptionStatus = SubscriptionStatus.ACTIVE,
) -> Subscription:
    return Subscription(
        id=sub_id,
        customer_id=customer_id,
        plan_id="plan_pro",
        plan_name="Pro",
        amount_cents=amount_cents,
        status=status,
        created_at=datetime.utcnow() - timedelta(days=200),
    )


def make_payment(
    payment_id: str = "pay_1",
    subscription_id: str = "sub_1",
    customer_id: str = "cust_1",
    amount_cents: int = 2999,
    status: PaymentStatus = PaymentStatus.FAILED,
    failure_code: FailureCode = FailureCode.INSUFFICIENT_FUNDS,
    attempt_count: int = 1,
) -> Payment:
    return Payment(
        id=payment_id,
        subscription_id=subscription_id,
        customer_id=customer_id,
        amount_cents=amount_cents,
        status=status,
        failure_code=failure_code,
        attempt_count=attempt_count,
    )
