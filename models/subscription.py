from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class SubscriptionStatus(str, Enum):
    ACTIVE = "active"
    PAST_DUE = "past_due"
    PAUSED = "paused"
    CANCELLED = "cancelled"
    TRIALING = "trialing"


@dataclass
class Subscription:
    id: str
    customer_id: str
    plan_id: str
    plan_name: str
    amount_cents: int                          # e.g. 2999 = $29.99
    currency: str = "usd"
    interval: str = "month"                   # month | year
    status: SubscriptionStatus = SubscriptionStatus.ACTIVE

    created_at: datetime = field(default_factory=datetime.utcnow)
    current_period_start: datetime = field(default_factory=datetime.utcnow)
    current_period_end: Optional[datetime] = None
    trial_end: Optional[datetime] = None
    cancelled_at: Optional[datetime] = None
    past_due_since: Optional[datetime] = None

    # Billing history signals
    consecutive_failures: int = 0
    total_successful_payments: int = 0
    lifetime_value_cents: int = 0

    @property
    def amount_dollars(self) -> float:
        return self.amount_cents / 100

    @property
    def days_past_due(self) -> int:
        if self.past_due_since is None:
            return 0
        return (datetime.utcnow() - self.past_due_since).days

    @property
    def is_recoverable(self) -> bool:
        """Past-due subscriptions within the recovery window."""
        return (
            self.status == SubscriptionStatus.PAST_DUE
            and self.days_past_due <= 28
        )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "customer_id": self.customer_id,
            "plan_name": self.plan_name,
            "amount_dollars": self.amount_dollars,
            "currency": self.currency,
            "interval": self.interval,
            "status": self.status.value,
            "days_past_due": self.days_past_due,
            "consecutive_failures": self.consecutive_failures,
            "is_recoverable": self.is_recoverable,
        }
