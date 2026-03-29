"""Tests for the ChurnRiskScorer."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from engine.churn import ChurnRiskLevel, ChurnRiskScorer
from models.customer import Customer
from models.subscription import Subscription, SubscriptionStatus
from tests.fixtures import make_customer, make_subscription


class TestChurnRiskScorer:
    def setup_method(self):
        self.scorer = ChurnRiskScorer()

    def test_healthy_customer_scores_low(self):
        customer = make_customer(feature_usage_score=1.0, nps_score=10)
        customer.last_login_at = datetime.utcnow() - timedelta(days=1)
        sub = make_subscription(status=SubscriptionStatus.ACTIVE)
        sub.consecutive_failures = 0
        # Give the sub a long tenure
        sub.created_at = datetime.utcnow() - timedelta(days=400)

        result = self.scorer.score(customer, sub)
        assert result.level == ChurnRiskLevel.LOW
        assert result.score < 0.30

    def test_payment_failures_increase_score(self):
        customer = make_customer()
        sub_no_failures = make_subscription()
        sub_no_failures.consecutive_failures = 0
        sub_with_failures = make_subscription()
        sub_with_failures.consecutive_failures = 4

        score_low = self.scorer.score(customer, sub_no_failures).score
        score_high = self.scorer.score(customer, sub_with_failures).score
        assert score_high > score_low

    def test_inactive_customer_scores_higher(self):
        active = make_customer()
        active.last_login_at = datetime.utcnow() - timedelta(days=2)
        inactive = make_customer()
        inactive.last_login_at = datetime.utcnow() - timedelta(days=90)

        sub = make_subscription()
        assert self.scorer.score(inactive, sub).score > self.scorer.score(active, sub).score

    def test_detractor_nps_raises_score(self):
        promoter = make_customer(nps_score=10)
        detractor = make_customer(nps_score=2)
        sub = make_subscription()

        assert self.scorer.score(detractor, sub).score > self.scorer.score(promoter, sub).score

    def test_critical_customer_gets_discount_recommendation(self):
        customer = make_customer(feature_usage_score=0.05, nps_score=1)
        customer.last_login_at = datetime.utcnow() - timedelta(days=100)
        sub = make_subscription()
        sub.consecutive_failures = 4
        sub.past_due_since = datetime.utcnow() - timedelta(days=15)
        sub.created_at = datetime.utcnow() - timedelta(days=400)

        result = self.scorer.score(customer, sub)
        assert result.level in (ChurnRiskLevel.HIGH, ChurnRiskLevel.CRITICAL)
        assert any("discount" in a.lower() or "retention" in a.lower() for a in result.recommended_actions)

    def test_expiring_card_raises_score(self):
        customer_ok = make_customer()
        customer_expiring = make_customer()
        customer_expiring.card_expiry = datetime.utcnow() + timedelta(days=20)

        sub = make_subscription()
        assert self.scorer.score(customer_expiring, sub).score > self.scorer.score(customer_ok, sub).score

    def test_score_clamped_to_0_1(self):
        customer = make_customer(feature_usage_score=0.0, nps_score=0)
        customer.payment_method_valid = False
        customer.last_login_at = datetime.utcnow() - timedelta(days=200)
        sub = make_subscription()
        sub.consecutive_failures = 10
        sub.past_due_since = datetime.utcnow() - timedelta(days=30)

        result = self.scorer.score(customer, sub)
        assert 0.0 <= result.score <= 1.0

    def test_new_subscription_has_higher_risk(self):
        customer = make_customer()
        new_sub = make_subscription()
        new_sub.created_at = datetime.utcnow() - timedelta(days=10)
        old_sub = make_subscription()
        old_sub.created_at = datetime.utcnow() - timedelta(days=500)

        assert self.scorer.score(customer, new_sub).score > self.scorer.score(customer, old_sub).score
