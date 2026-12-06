"""AI provider health check API endpoints."""

from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.schemas.ai import AIHealthResponse
from app.services.gemini_service import GeminiService

router = APIRouter(prefix="/api/ai", tags=["AI"])


@router.get("/health", response_model=AIHealthResponse)
def ai_health_check(
    settings: Settings = Depends(get_settings),
) -> AIHealthResponse:
    """Perform a minimal live connectivity check against the Gemini API."""
    return GeminiService.check_health(settings)
