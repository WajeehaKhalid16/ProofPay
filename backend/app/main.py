"""ProofPay FastAPI application entry point.

Run locally (from the backend directory):
    uvicorn app.main:app --reload
"""

from collections.abc import AsyncIterator
import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api import api_router
from app.agents.prompts.extraction import SYSTEM_PROMPT as EXTRACTION_SYSTEM_PROMPT
from app.agents.providers import ProviderNotConfigured, build_provider
from app.config import Settings, get_settings
from app.db import init_db
from app.errors import register_error_handlers
from app.host_guard import HostGuardMiddleware
from app.identity.ratelimit import SignInLimiter

DESCRIPTION = (
    "Human-approved agreements. AI-powered payments. Enforced boundaries. "
    "A deterministic Authorization Gateway decides every invoice request using only the "
    "agreement version both parties approved; only the gateway can create PayPal Sandbox invoices. "
    "Prototype: PayPal Sandbox only, no real money."
)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    # API responses carry session tokens, access keys (once) and audit data: never cache them.
    "Cache-Control": "no-store",
}


def _warm_up_model(settings: Settings) -> None:
    """Load the local AI model in the background at startup. Never blocks or fails startup."""
    if not settings.llm_warmup:
        return
    try:
        provider = build_provider(settings)
    except ProviderNotConfigured:
        return

    def run() -> None:
        try:
            provider.warm_up(EXTRACTION_SYSTEM_PROMPT)
            logging.getLogger("proofpay.ai").info("AI model '%s' is loaded.", provider.model)
        except Exception:  # noqa: BLE001 - warm-up is an optimisation only
            logging.getLogger("proofpay.ai").info("AI model warm-up skipped: the model server did not answer.")

    threading.Thread(target=run, name="ai-warmup", daemon=True).start()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        init_db(settings.resolved_database_path)
        _warm_up_model(settings)
        yield

    app = FastAPI(title="ProofPay API", description=DESCRIPTION, version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.signin_limiter = SignInLimiter()

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            for name, value in SECURITY_HEADERS.items():
                response.headers.setdefault(name, value)
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Idempotency-Key", "If-Match", "Authorization"],
        expose_headers=["Content-Disposition", "X-Content-SHA256"],
    )
    # Added last so it runs first: reject unexpected Host headers (DNS rebinding).
    app.add_middleware(HostGuardMiddleware, allowed_hosts=settings.allowed_host_list)

    register_error_handlers(app)
    app.include_router(api_router)
    return app


app = create_app()
