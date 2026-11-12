from fastapi import APIRouter

from app.api.routes import audit, drafts, extraction, health, memory, messages, payments, projects, versions

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
api_router.include_router(projects.router)
api_router.include_router(messages.router)
api_router.include_router(drafts.router)
api_router.include_router(extraction.router)
api_router.include_router(versions.router)
api_router.include_router(memory.router)
api_router.include_router(payments.router)
api_router.include_router(audit.router)

__all__ = ["api_router"]
