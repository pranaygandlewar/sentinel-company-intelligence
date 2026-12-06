"""Pydantic schemas for AI provider connectivity checks."""

from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel


class AIConnectivityStatus(str, Enum):
    """Sanitized status outcomes for AI provider health checks."""

    CONNECTED = "connected"
    MISSING_API_KEY = "missing_api_key"
    AUTHENTICATION_ERROR = "authentication_error"
    QUOTA_EXHAUSTED = "quota_exceeded"
    PROVIDER_ERROR = "provider_error"


class AIHealthResponse(BaseModel):
    """Structured response returned by GET /api/ai/health."""

    status: AIConnectivityStatus
    provider: str = "gemini"
    model: str
    message: str
    latency_ms: Optional[int] = None
    timestamp: datetime
