from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class Customer:
    id: str
    email: str
    name: str
    created_at: datetime = field(default_factory=datetime.utcnow)

    # Payment health signals
    payment_method_valid: bool = True
    payment_method_type: str = "card"          # card | bank | wallet
    card_expiry: Optional[datetime] = None
    card_last4: Optional[str] = None

    # Engagement signals (used for churn scoring)
    last_login_at: Optional[datetime] = None
    last_active_at: Optional[datetime] = None
    support_tickets_90d: int = 0
    feature_usage_score: float = 1.0           # 0.0–1.0; 1.0 = fully engaged
    nps_score: Optional[int] = None            # 0–10 if collected

    # Lifecycle
    churned_at: Optional[datetime] = None
    churn_reason: Optional[str] = None

    # Recovery metadata
    in_dunning: bool = False
    recovery_paused: bool = False              # manual override

    @property
    def is_churned(self) -> bool:
        return self.churned_at is not None

    @property
    def days_since_login(self) -> Optional[int]:
        if self.last_login_at is None:
            return None
        return (datetime.utcnow() - self.last_login_at).days

    @property
    def card_is_expiring_soon(self) -> bool:
        if self.card_expiry is None:
            return False
        delta = self.card_expiry - datetime.utcnow()
        return 0 <= delta.days <= 45

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "email": self.email,
            "name": self.name,
            "payment_method_valid": self.payment_method_valid,
            "payment_method_type": self.payment_method_type,
            "card_last4": self.card_last4,
            "card_is_expiring_soon": self.card_is_expiring_soon,
            "last_login_at": self.last_login_at.isoformat() if self.last_login_at else None,
            "feature_usage_score": self.feature_usage_score,
            "nps_score": self.nps_score,
            "in_dunning": self.in_dunning,
            "is_churned": self.is_churned,
        }
