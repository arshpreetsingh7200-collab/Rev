"""
Simple arithmetic calculator engine.
"""
from __future__ import annotations

from enum import Enum


class Operation(str, Enum):
    ADD = "add"
    SUBTRACT = "subtract"
    MULTIPLY = "multiply"
    DIVIDE = "divide"


class CalculatorError(ValueError):
    pass


class Calculator:
    """Stateless arithmetic calculator."""

    def calculate(self, a: float, b: float, operation: Operation) -> float:
        if operation == Operation.ADD:
            return a + b
        if operation == Operation.SUBTRACT:
            return a - b
        if operation == Operation.MULTIPLY:
            return a * b
        if operation == Operation.DIVIDE:
            if b == 0:
                raise CalculatorError("Division by zero")
            return a / b
        raise CalculatorError(f"Unknown operation: {operation}")
