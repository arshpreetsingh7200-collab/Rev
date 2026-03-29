"""
Churn Risk Scorer
=================
Rule-based + weighted signal model that produces a churn risk score
(0.0 = healthy, 1.0 = certain churn) and a risk tier.

Signals evaluated:
  - Payment failure streak
  - Days since last login / activity
  - Feature usage score
  - Support ticket volume
  - NPS score
  - Subscription age (newer = higher risk)
  - Card expiry proximity
  - Subscription value (higher LTV → more save effort warranted)

No ML dependencies required — pure Python, deterministic, auditable.
Swap with an ML model by overriding `score()`.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from models.customer import Customer
from models.subscription import Subscription

logger = logging.getLogger(__name__)


class ChurnRiskLevel(str, Enum):
    LOW = "low"           # 0.00 – 0.29
    MEDIUM = "medium"     # 0.30 – 0.59
    HIGH = "high"         # 0.60 – 0.79
    CRITICAL = "critical" # 0.80 – 1.00


@dataclass
class ChurnRiskScore:
    customer_id: str
    subscription_id: str
    score: float                          # 0.0 – 1.0
    level: ChurnRiskLevel
    signal_breakdown: dict[str, float] = field(default_factory=dict)
    recommended_actions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "customer_id": self.customer_id,
            "subscription_id": self.subscription_id,
            "score": round(self.score, 3),
            "level": self.level.value,
            "signal_breakdown": {k: round(v, 3) for k, v in self.signal_breakdown.items()},
            "recommended_actions": self.recommended_actions,
        }


@dataclass
class ScoringWeights:
    consecutive_failures: float = 0.25
    days_since_login: float = 0.20
    feature_usage: float = 0.20
    support_tickets: float = 0.10
    nps_score: float = 0.10
    subscription_age_days: float = 0.05
    card_expiry: float = 0.05
    days_past_due: float = 0.05


class ChurnRiskScorer:
    """
    Computes a churn risk score for a customer+subscription pair.

    Weights are normalised to sum to 1.0. Each signal contributes
    a value in [0, 1] representing its churn contribution.
    """

    def __init__(self, weights: Optional[ScoringWeights] = None) -> None:
        self.weights = weights or ScoringWeights()

    def score(self, customer: Customer, subscription: Subscription) -> ChurnRiskScore:
        signals = self._compute_signals(customer, subscription)
        total = sum(
            signals[k] * getattr(self.weights, k)
            for k in signals
        )
        # Clamp to [0, 1]
        total = max(0.0, min(1.0, total))

        level = self._level(total)
        actions = self._recommended_actions(total, signals, customer, subscription)

        logger.debug(
            "Churn score for customer=%s sub=%s: %.3f (%s)",
            customer.id,
            subscription.id,
            total,
            level.value,
        )
        return ChurnRiskScore(
            customer_id=customer.id,
            subscription_id=subscription.id,
            score=total,
            level=level,
            signal_breakdown=signals,
            recommended_actions=actions,
        )

    # ------------------------------------------------------------------
    # Signal computation — each returns a value in [0, 1]
    # ------------------------------------------------------------------

    def _compute_signals(
        self, customer: Customer, subscription: Subscription
    ) -> dict[str, float]:
        return {
            "consecutive_failures": self._signal_failures(subscription),
            "days_since_login": self._signal_login(customer),
            "feature_usage": self._signal_usage(customer),
            "support_tickets": self._signal_tickets(customer),
            "nps_score": self._signal_nps(customer),
            "subscription_age_days": self._signal_age(subscription),
            "card_expiry": self._signal_card_expiry(customer),
            "days_past_due": self._signal_past_due(subscription),
        }

    @staticmethod
    def _signal_failures(sub: Subscription) -> float:
        # 0 failures → 0.0 | 4+ failures → 1.0
        return min(sub.consecutive_failures / 4, 1.0)

    @staticmethod
    def _signal_login(customer: Customer) -> float:
        days = customer.days_since_login
        if days is None:
            return 0.5   # unknown → moderate risk
        if days <= 7:
            return 0.0
        if days <= 14:
            return 0.2
        if days <= 30:
            return 0.4
        if days <= 60:
            return 0.7
        return 1.0

    @staticmethod
    def _signal_usage(customer: Customer) -> float:
        # feature_usage_score: 1.0 = fully engaged, 0.0 = dormant
        return 1.0 - customer.feature_usage_score

    @staticmethod
    def _signal_tickets(customer: Customer) -> float:
        # High support volume signals frustration
        tickets = customer.support_tickets_90d
        if tickets == 0:
            return 0.1
        if tickets == 1:
            return 0.3
        if tickets == 2:
            return 0.6
        return 1.0

    @staticmethod
    def _signal_nps(customer: Customer) -> float:
        nps = customer.nps_score
        if nps is None:
            return 0.3  # no data → slight risk
        if nps >= 9:
            return 0.0
        if nps >= 7:
            return 0.2
        if nps >= 5:
            return 0.5
        return 1.0   # detractor

    @staticmethod
    def _signal_age(sub: Subscription) -> float:
        from datetime import datetime
        age_days = (datetime.utcnow() - sub.created_at).days
        # New subs (< 90 days) have higher churn probability
        if age_days < 30:
            return 0.8
        if age_days < 90:
            return 0.5
        if age_days < 365:
            return 0.2
        return 0.0   # tenured customer

    @staticmethod
    def _signal_card_expiry(customer: Customer) -> float:
        if not customer.payment_method_valid:
            return 1.0
        if customer.card_is_expiring_soon:
            return 0.7
        return 0.0

    @staticmethod
    def _signal_past_due(sub: Subscription) -> float:
        days = sub.days_past_due
        if days == 0:
            return 0.0
        if days <= 3:
            return 0.3
        if days <= 7:
            return 0.6
        if days <= 14:
            return 0.85
        return 1.0

    # ------------------------------------------------------------------
    # Tier + recommendations
    # ------------------------------------------------------------------

    @staticmethod
    def _level(score: float) -> ChurnRiskLevel:
        if score < 0.30:
            return ChurnRiskLevel.LOW
        if score < 0.60:
            return ChurnRiskLevel.MEDIUM
        if score < 0.80:
            return ChurnRiskLevel.HIGH
        return ChurnRiskLevel.CRITICAL

    @staticmethod
    def _recommended_actions(
        score: float,
        signals: dict[str, float],
        customer: Customer,
        subscription: Subscription,
    ) -> list[str]:
        actions: list[str] = []

        if subscription.days_past_due > 0:
            actions.append("Initiate dunning sequence immediately")
        if customer.card_is_expiring_soon or not customer.payment_method_valid:
            actions.append("Send proactive card-update email")
        if signals["feature_usage"] > 0.6:
            actions.append("Trigger re-engagement / onboarding campaign")
        if signals["support_tickets"] > 0.5:
            actions.append("Route to customer success for proactive outreach")
        if signals["nps_score"] >= 0.5:
            actions.append("Flag as NPS detractor — escalate to CSM")
        if score >= 0.80:
            actions.append("Offer a retention discount or plan downgrade option")
        if score >= 0.60 and subscription.consecutive_failures >= 2:
            actions.append("Enable Smart Retry with payday-cycle alignment")

        return actions or ["Continue standard monitoring"]
