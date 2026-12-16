"""FastAPI entrypoint."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.database import init_db
from app.routers import analyses, customers, email_accounts, oauth, webhooks

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Competitive Analysis API",
    summary="Proof of concept: reusable n8n research workflow, per-customer email, evidence-backed reports.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/health", tags=["health"])
def health() -> dict:
    settings = get_settings()
    return {
        "status": "ok",
        "execution_mode": settings.execution_mode,
        "llm_configured": settings.llm_configured,
    }


app.include_router(customers.router)
app.include_router(email_accounts.router)
app.include_router(oauth.router)
app.include_router(analyses.router)
app.include_router(webhooks.router)
