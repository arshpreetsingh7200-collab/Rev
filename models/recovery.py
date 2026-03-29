from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class RecoveryStatus(str, Enum):
    SCHEDULED = "scheduled"
    IN_PROGRESS = "in_progress"
    RECOVERED = "recovered"
    FAILED = "failed"
    ABANDONED = "abandoned"


class DunningStep(str, Enum):
    """Ordered communication steps in a dunning sequence."""
    SOFT_REMINDER = "soft_reminder"            # Day 1: friendly nudge
    CARD_UPDATE_REQUEST = "card_update_request"  # Day 3: ask to update card
    URGENT_NOTICE = "urgent_notice"            # Day 7: access warning
    FINAL_WARNING = "final_warning"            # Day 14: last chance
    CANCELLATION_NOTICE = "cancellation_notice"  # Day 21: cancelled notice
    WIN_BACK_OFFER = "win_back_offer"          # Day 28: discount offer


@dataclass
class RecoveryAttempt:
    id: str
    payment_id: str
    subscription_id: str
    customer_id: str

    status: RecoveryStatus = RecoveryStatus.SCHEDULED
    dunning_step: Optional[DunningStep] = None

    created_at: datetime = field(default_factory=datetime.utcnow)
    last_action_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None

    # Outcome tracking
    retry_count: int = 0
    emails_sent: int = 0
    sms_sent: int = 0
    recovered_at: Optional[datetime] = None
    amount_recovered_cents: int = 0

    # Offer state (win-back / discount)
    offer_sent: bool = False
    offer_accepted: bool = False
    discount_percent: int = 0

    notes: str = ""

    def mark_recovered(self, amount_cents: int) -> None:
        self.status = RecoveryStatus.RECOVERED
        self.recovered_at = datetime.utcnow()
        self.resolved_at = datetime.utcnow()
        self.amount_recovered_cents = amount_cents

    def mark_abandoned(self, reason: str = "") -> None:
        self.status = RecoveryStatus.ABANDONED
        self.resolved_at = datetime.utcnow()
        self.notes = reason

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "payment_id": self.payment_id,
            "subscription_id": self.subscription_id,
            "customer_id": self.customer_id,
            "status": self.status.value,
            "dunning_step": self.dunning_step.value if self.dunning_step else None,
            "retry_count": self.retry_count,
            "emails_sent": self.emails_sent,
            "recovered_at": self.recovered_at.isoformat() if self.recovered_at else None,
            "amount_recovered_dollars": self.amount_recovered_cents / 100,
            "offer_sent": self.offer_sent,
            "offer_accepted": self.offer_accepted,
            "discount_percent": self.discount_percent,
        }
