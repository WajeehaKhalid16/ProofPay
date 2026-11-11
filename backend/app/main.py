"""ProofPay FastAPI application entry point.

Run locally (from the backend directory):
    uvicorn app.main:app --reload
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.host_guard import HostGuardMiddleware

from app.api import api_router
from app.config import Settings, get_settings
from app.db import init_db
from app.errors import register_error_handlers

DESCRIPTION = (
    "Human-approved agreements. AI-powered payments. Enforced boundaries. "
    "Prototype in progress: workspaces and editable agreement drafts exist today. "
    "In a later phase, a deterministic Authorization Gateway will decide invoice "
    "requests based only on agreement versions both parties approved."
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        init_db(settings.resolved_database_path)
        yield

    app = FastAPI(title="ProofPay API", description=DESCRIPTION, version="0.1.0", lifespan=lifespan)
    app.state.settings = settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Idempotency-Key", "If-Match"],
    )
    # Added last so it runs first: reject unexpected Host headers (DNS rebinding).
    app.add_middleware(HostGuardMiddleware, allowed_hosts=settings.allowed_host_list)

    register_error_handlers(app)
    app.include_router(api_router)
    return app


app = create_app()
