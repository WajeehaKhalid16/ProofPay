from fastapi import APIRouter

from app.api.routes import drafts, extraction, health, messages, projects

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
api_router.include_router(projects.router)
api_router.include_router(messages.router)
api_router.include_router(drafts.router)
api_router.include_router(extraction.router)

__all__ = ["api_router"]
