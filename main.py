"""
Payment Failure & Churn Recovery Engine
========================================
FastAPI application entry point.

Run locally:
    uvicorn main:app --reload

Environment variables (optional):
    PORT            — default 8000
    LOG_LEVEL       — default INFO
    BASE_URL        — base URL for payment-update links
"""
import logging
import os

import uvicorn
from fastapi import FastAPI

from api.routes import router

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

app = FastAPI(
    title="Payment & Churn Recovery Engine",
    description=(
        "Automated engine for recovering failed payments and preventing "
        "subscription churn through smart retries, dunning campaigns, and "
        "churn risk scoring."
    ),
    version="1.0.0",
)

app.include_router(router, prefix="/recovery")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=False)
