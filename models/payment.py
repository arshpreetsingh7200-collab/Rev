from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class PaymentStatus(str, Enum):
    PENDING = "pending"
    SUCCESS = "success"
    FAILED = "failed"
    RETRYING = "retrying"
    ABANDONED = "abandoned"


class FailureCode(str, Enum):
    """Normalised failure codes across payment processors."""
    # Retryable
    INSUFFICIENT_FUNDS = "insufficient_funds"
    DO_NOT_HONOR = "do_not_honor"
    PROCESSING_ERROR = "processing_error"
    NETWORK_ERROR = "network_error"
    CALL_ISSUER = "call_issuer"
    TRY_AGAIN_LATER = "try_again_later"

    # Card-update required
    CARD_EXPIRED = "card_expired"
    INCORRECT_CVC = "incorrect_cvc"
    INCORRECT_NUMBER = "incorrect_number"
    LOST_CARD = "lost_card"
    STOLEN_CARD = "stolen_card"
    CARD_NOT_SUPPORTED = "card_not_supported"
    CARD_VELOCITY_EXCEEDED = "card_velocity_exceeded"

    # Do-not-retry / fraud
    FRAUDULENT = "fraudulent"
    BLOCKED = "blocked"
    PICKUP_CARD = "pickup_card"
    AUTHENTICATION_REQUIRED = "authentication_required"

    UNKNOWN = "unknown"


# Codes that benefit from automatic retries vs. requiring customer action
RETRYABLE_CODES = {
    FailureCode.INSUFFICIENT_FUNDS,
    FailureCode.DO_NOT_HONOR,
    FailureCode.PROCESSING_ERROR,
    FailureCode.NETWORK_ERROR,
    FailureCode.CALL_ISSUER,
    FailureCode.TRY_AGAIN_LATER,
    FailureCode.UNKNOWN,
}

CARD_UPDATE_CODES = {
    FailureCode.CARD_EXPIRED,
    FailureCode.INCORRECT_CVC,
    FailureCode.INCORRECT_NUMBER,
    FailureCode.LOST_CARD,
    FailureCode.STOLEN_CARD,
    FailureCode.CARD_NOT_SUPPORTED,
}

DO_NOT_RETRY_CODES = {
    FailureCode.FRAUDULENT,
    FailureCode.BLOCKED,
    FailureCode.PICKUP_CARD,
}


@dataclass
class Payment:
    id: str
    subscription_id: str
    customer_id: str
    amount_cents: int
    currency: str = "usd"
    status: PaymentStatus = PaymentStatus.PENDING

    created_at: datetime = field(default_factory=datetime.utcnow)
    processed_at: Optional[datetime] = None
    next_retry_at: Optional[datetime] = None

    failure_code: Optional[FailureCode] = None
    failure_message: Optional[str] = None
    processor_charge_id: Optional[str] = None

    attempt_count: int = 0
    max_attempts: int = 4

    @property
    def is_retryable(self) -> bool:
        if self.failure_code in DO_NOT_RETRY_CODES:
            return False
        if self.failure_code in CARD_UPDATE_CODES:
            return False
        return self.attempt_count < self.max_attempts

    @property
    def requires_card_update(self) -> bool:
        return self.failure_code in CARD_UPDATE_CODES

    @property
    def is_hard_blocked(self) -> bool:
        return self.failure_code in DO_NOT_RETRY_CODES

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "subscription_id": self.subscription_id,
            "customer_id": self.customer_id,
            "amount_dollars": self.amount_cents / 100,
            "currency": self.currency,
            "status": self.status.value,
            "failure_code": self.failure_code.value if self.failure_code else None,
            "failure_message": self.failure_message,
            "attempt_count": self.attempt_count,
            "max_attempts": self.max_attempts,
            "is_retryable": self.is_retryable,
            "requires_card_update": self.requires_card_update,
            "next_retry_at": self.next_retry_at.isoformat() if self.next_retry_at else None,
        }
