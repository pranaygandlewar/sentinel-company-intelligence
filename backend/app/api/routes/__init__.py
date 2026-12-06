"""API route modules."""

from app.api.routes.ai import router as ai_router
from app.api.routes.health import router as health_router
from app.api.routes.investigations import router as investigations_router

__all__ = ["ai_router", "health_router", "investigations_router"]
