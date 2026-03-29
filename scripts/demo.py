"""
Quick end-to-end demonstration of the Recovery Engine.

Run with:
    python scripts/demo.py
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import logging
from datetime import datetime, timedelta

from engine.orchestrator import RecoveryOrchestrator
from models.customer import Customer
from models.payment import FailureCode, Payment, PaymentStatus
from models.subscription import Subscription, SubscriptionStatus

logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")


def main():
    print("\n" + "=" * 60)
    print("  Payment & Churn Recovery Engine — Demo")
    print("=" * 60)

    # --- Setup -----------------------------------------------------------
    attempt_count = {"n": 0}

    def mock_charge(payment: Payment) -> bool:
        """Fails first 2 attempts, succeeds on 3rd."""
        attempt_count["n"] += 1
        success = attempt_count["n"] >= 3
        print(f"  💳  Charge attempt #{attempt_count['n']}: {'✅ SUCCESS' if success else '❌ FAILED'}")
        return success

    customer = Customer(
        id="cust_demo",
        email="bob@example.com",
        name="Bob Builder",
        payment_method_valid=True,
        feature_usage_score=0.6,
        nps_score=7,
        last_login_at=datetime.utcnow() - timedelta(days=12),
        support_tickets_90d=1,
    )
    sub = Subscription(
        id="sub_demo",
        customer_id="cust_demo",
        plan_id="plan_growth",
        plan_name="Growth",
        amount_cents=4999,
        status=SubscriptionStatus.ACTIVE,
        created_at=datetime.utcnow() - timedelta(days=180),
    )
    payment = Payment(
        id="pay_demo",
        subscription_id="sub_demo",
        customer_id="cust_demo",
        amount_cents=4999,
        status=PaymentStatus.FAILED,
        attempt_count=1,
    )

    orch = RecoveryOrchestrator(
        customers={"cust_demo": customer},
        subscriptions={"sub_demo": sub},
        payments={"pay_demo": payment},
        charge_fn=mock_charge,
    )

    # --- Step 1: Record initial failure ----------------------------------
    print("\n[1] Recording payment failure (insufficient funds)...")
    recovery = orch.on_payment_failed(payment, FailureCode.INSUFFICIENT_FUNDS)
    print(f"    Recovery created: {recovery.id}")
    print(f"    Next retry at:    {payment.next_retry_at}")
    print(f"    Sub status:       {sub.status.value}")

    # --- Step 2: Churn risk score ----------------------------------------
    print("\n[2] Churn risk assessment...")
    risk = orch.score_churn_risk("cust_demo", "sub_demo")
    print(f"    Score: {risk.score:.3f}  Level: {risk.level.value.upper()}")
    for action in risk.recommended_actions:
        print(f"    → {action}")

    # --- Step 3: Daily tick (simulates scheduler) ----------------------
    print("\n[3] Running daily scheduler tick (retrying due payments)...")
    # Wind back the next_retry_at so the tick fires
    payment.next_retry_at = datetime.utcnow() - timedelta(seconds=1)
    summary = orch.run_daily_tick()
    print(f"    Retries executed: {summary['retries_executed']}")
    print(f"    Retries succeeded: {summary['retries_succeeded']}")

    # --- Step 4: Second tick (should succeed) ----------------------------
    if payment.status != PaymentStatus.SUCCESS:
        print("\n[4] Second daily tick...")
        payment.next_retry_at = datetime.utcnow() - timedelta(seconds=1)
        summary2 = orch.run_daily_tick()
        print(f"    Retries executed: {summary2['retries_executed']}")
        print(f"    Retries succeeded: {summary2['retries_succeeded']}")

    # --- Step 5: Summary -------------------------------------------------
    print("\n[5] Recovery dashboard:")
    dash = orch.get_recovery_summary()
    for k, v in dash.items():
        print(f"    {k}: {v}")

    final_recovery = orch._recoveries.get(recovery.id)
    if final_recovery:
        print(f"\n    Final recovery status: {final_recovery.status.value.upper()}")
        if final_recovery.amount_recovered_cents:
            print(f"    Amount recovered: ${final_recovery.amount_recovered_cents / 100:.2f}")

    print("\n" + "=" * 60 + "\n")


if __name__ == "__main__":
    main()
