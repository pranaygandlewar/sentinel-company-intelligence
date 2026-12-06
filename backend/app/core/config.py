"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import List, Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """SENTINEL backend configuration settings."""

    app_name: str = "SENTINEL Intelligence API"
    app_version: str = "0.1.0"
    environment: str = "development"
    debug: bool = True

    api_host: str = "127.0.0.1"
    api_port: int = 8000

    database_url: str = "sqlite:///./sentinel.db"
    cors_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:5174,http://127.0.0.1:5174"
    )

    # Gemini AI provider configuration
    gemini_api_key: Optional[str] = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_timeout_seconds: float = 10.0
    verification_timeout_seconds: float = 30.0
    analysis_timeout_seconds: float = 30.0

    # Research Agent configuration & limits
    research_max_pages: int = 8
    research_timeout_seconds: float = 10.0
    research_max_response_bytes: int = 8_388_608  # 8 MiB
    research_truncate_oversized_html: bool = True
    research_max_redirects: int = 5
    research_max_extracted_chars: int = 20_000
    research_user_agent: str = "SENTINEL-ResearchAgent/0.2"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origin_list(self) -> List[str]:
        """Parse comma-separated CORS origins into a clean list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
