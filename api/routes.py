"""
FastAPI routes for the Recovery Engine.

Mount this router in your application:

    from api import router
    app.include_router(router, prefix="/recovery")
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Path
from pydantic import BaseModel

from engine.calculator import Calculator, CalculatorError, Operation
from engine.orchestrator import RecoveryOrchestrator
from models.customer import Customer
from models.payment import FailureCode, Payment, PaymentStatus
from models.subscription import Subscription, SubscriptionStatus

router = APIRouter(tags=["recovery"])

# ---------------------------------------------------------------------------
# Calculator endpoints
# ---------------------------------------------------------------------------

_calculator = Calculator()


class CalculateRequest(BaseModel):
    a: float
    b: float
    operation: Operation


@router.post("/calculator", tags=["calculator"], summary="Perform arithmetic calculation")
def calculate(req: CalculateRequest) -> dict[str, Any]:
    try:
        result = _calculator.calculate(req.a, req.b, req.operation)
    except CalculatorError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"a": req.a, "b": req.b, "operation": req.operation, "result": result}

# ---------------------------------------------------------------------------
# Dependency — swap this for a real factory bound to your DB session
# ---------------------------------------------------------------------------

_orchestrator: RecoveryOrchestrator | None = None


def get_orchestrator() -> RecoveryOrchestrator:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = RecoveryOrchestrator()
    return _orchestrator


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------

class PaymentFailedRequest(BaseModel):
    payment_id: str
    subscription_id: str
    customer_id: str
    amount_cents: int
    currency: str = "usd"
    failure_code: str = "unknown"
    failure_message: str = ""


class PaymentSucceededRequest(BaseModel):
    payment_id: str
    subscription_id: str
    customer_id: str
    amount_cents: int
    currency: str = "usd"


class CardUpdatedRequest(BaseModel):
    customer_id: str


class RegisterCustomerRequest(BaseModel):
    id: str
    email: str
    name: str
    payment_method_type: str = "card"


class RegisterSubscriptionRequest(BaseModel):
    id: str
    customer_id: str
    plan_id: str
    plan_name: str
    amount_cents: int
    currency: str = "usd"
    interval: str = "month"


# ---------------------------------------------------------------------------
# Registration endpoints
# ---------------------------------------------------------------------------

@router.post("/customers", summary="Register a customer")
def register_customer(
    req: RegisterCustomerRequest,
    orch: RecoveryOrchestrator = Depends(get_orchestrator),
) -> dict[str, Any]:
    customer = Customer(
        id=req.id,
        email=req.email,
        name=req.name,
        payment_method_type=req.payment_method_type,
    )
    orch._customers[customer.id] = customer
    return customer.to_dict()


@router.post("/subscriptions", summary="Register a subscription")
def register_subscription(
    req: RegisterSubscriptionRequest,
    orch: RecoveryOrchestrator = Depends(get_orchestrator),
) -> dict[str, Any]:
    if req.customer_id not in orch._customers:
        raise HTTPException(404, f"Customer {req.customer_id} not found")
    sub = Subscription(
        id=req.id,
        customer_id=req.customer_id,
        plan_id=req.plan_id,
        plan_name=req.plan_name,
        amount_cents=req.amount_cents,
        currency=req.currency,
        interval=req.interval,
        status=SubscriptionStatus.ACTIVE,
    )
    orch._subscriptions[sub.id] = sub
    return sub.to_dict()


# ---------------------------------------------------------------------------
# Webhook event endpoints
# ---------------------------------------------------------------------------

@router.post("/events/payment-failed", summary="Handle a payment failure event")
def payment_failed(
    req: PaymentFailedRequest,
    orch: RecoveryOrchestrator = Depends(get_orchestrator),
) -> dict[str, Any]:
    if req.subscription_id not in orch._subscriptions:
        raise HTTPException(404, f"Subscription {req.subscription_id} not found")
    if req.customer_id not in orch._customers:
        raise HTTPException(404, f"Customer {req.customer_id} not found")

    try:
        code = FailureCode(req.failure_code)
    except ValueError:
        code = FailureCode.UNKNOWN

    payment = orch._payments.get(req.payment_id) or Payment(
        id=req.payment_id,
        subscription_id=req.subscription_id,
        customer_id=req.customer_id,
        amount_cents=req.amount_cents,
        currency=req.currency,
        status=PaymentStatus.FAILED,
    )
    orch._payments[payment.id] = payment

    recovery = orch.on_payment_failed(payment, failure_code=code, failure_message=req.failure_message)
    return {
        "recovery": recovery.to_dict(),
        "payment": payment.to_dict(),
    }


@router.post("/events/payment-succeeded", summary="Handle a payment success event")
def payment_succeeded(
    req: PaymentSucceededRequest,
    orch: RecoveryOrchestrator = Depends(get_orchestrator),
) -> dict[str, Any]:
    payment = orch._payments.get(req.payment_id) or Payment(
        id=req.payment_id,
        subscription_id=req.subscription_id,
        customer_id=req.customer_id,
        amount_cents=req.amount_cents,
        currency=req.currency,
        status=PaymentStatus.SUCCESS,
    )
    orch._payments[payment.id] = payment

    if req.subscription_id not in orch._subscriptions:
        raise HTTPException(404, f"Subscription {req.subscription_id} not found")
    if req.customer_id not in orch._customers:
        raise HTTPException(404, f"Customer {req.customer_id} not found")

    orch.on_payment_succeeded(payment)
    return {"status": "recovered", "payment_id": req.payment_id}


@router.post("/events/card-updated", summary="Handle customer card update")
def card_updated(
    req: CardUpdatedRequest,
    orch: RecoveryOrchestrator = Depends(get_orchestrator),
) -> dict[str, Any]:
    if req.customer_id not in orch._customers:
        raise HTTPException(404, f"Customer {req.customer_id} not found")
    customer = orch._customers[req.customer_id]
    customer.payment_method_valid = True
    orch._customers[customer.id] = customer

    results = orch.handle_card_updated(req.customer_id)
    return {
        "customer_id": req.customer_id,
        "retries_triggered": len(results),
        "succeeded": sum(results),
    }


# ---------------------------------------------------------------------------
# Query endpoints
# ---------------------------------------------------------------------------

@router.get("/customers/{customer_id}/churn-risk", summary="Get churn risk score")
def churn_risk(
    customer_id: str = Path(...),
    orch: RecoveryOrchestrator = Depends(get_orchestrator),
) -> dict[str, Any]:
    customer = orch._customers.get(customer_id)
    if not customer:
        raise HTTPException(404, "Customer not found")

    subs = [s for s in orch._subscriptions.values() if s.customer_id == customer_id]
    if not subs:
        raise HTTPException(404, "No subscriptions found for customer")

    scores = [orch.churn_scorer.score(customer, s).to_dict() for s in subs]
    return {"customer_id": customer_id, "scores": scores}


@router.get("/recoveries", summary="List all recovery attempts")
def list_recoveries(
    orch: RecoveryOrchestrator = Depends(get_orchestrator),
) -> dict[str, Any]:
    return {
        "recoveries": [r.to_dict() for r in orch._recoveries.values()],
        "summary": orch.get_recovery_summary(),
    }


@router.get("/recoveries/{recovery_id}", summary="Get a recovery attempt")
def get_recovery(
    recovery_id: str = Path(...),
    orch: RecoveryOrchestrator = Depends(get_orchestrator),
) -> dict[str, Any]:
    recovery = orch._recoveries.get(recovery_id)
    if not recovery:
        raise HTTPException(404, "Recovery not found")
    return recovery.to_dict()


@router.post("/scheduler/tick", summary="Run the daily scheduler tick")
def daily_tick(
    orch: RecoveryOrchestrator = Depends(get_orchestrator),
) -> dict[str, Any]:
    summary = orch.run_daily_tick()
    return summary


@router.get("/dashboard", summary="Recovery dashboard metrics")
def dashboard(
    orch: RecoveryOrchestrator = Depends(get_orchestrator),
) -> dict[str, Any]:
    return orch.get_recovery_summary()
