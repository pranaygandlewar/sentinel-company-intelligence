"""Mocked unit and endpoint tests for GET /api/ai/health."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient
from google.genai import errors as genai_errors
import httpx2

from app.core.config import Settings, get_settings

TEST_SECRET_KEY = "super-secret-test-key-999"


def _make_settings(api_key: str | None = TEST_SECRET_KEY) -> Settings:
    return Settings(
        _env_file=None,
        gemini_api_key=api_key,
        gemini_model="gemini-3.5-flash-lite",
        gemini_timeout_seconds=8.0,
    )


def _mock_client_context(mock_generate_content: MagicMock) -> MagicMock:
    mock_client = MagicMock()
    mock_client.models.generate_content = mock_generate_content
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = False
    return mock_client


def test_ai_health_missing_api_key(client: TestClient) -> None:
    client.app.dependency_overrides[get_settings] = lambda: _make_settings(api_key="   ")

    with patch("app.services.gemini_service.genai.Client") as mock_client_cls:
        response = client.get("/api/ai/health")

    mock_client_cls.assert_not_called()
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "missing_api_key"
    assert data["provider"] == "gemini"
    assert data["model"] == "gemini-3.5-flash-lite"
    assert data["latency_ms"] is None
    assert TEST_SECRET_KEY not in response.text


def test_ai_health_connected(client: TestClient) -> None:
    client.app.dependency_overrides[get_settings] = lambda: _make_settings()
    mock_generate = MagicMock(return_value=SimpleNamespace(text="OK", candidates=[object()]))
    mock_client = _mock_client_context(mock_generate)

    with patch("app.services.gemini_service.genai.Client", return_value=mock_client) as mock_cls:
        response = client.get("/api/ai/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "connected"
    assert data["provider"] == "gemini"
    assert data["model"] == "gemini-3.5-flash-lite"
    assert isinstance(data["latency_ms"], int)
    assert data["latency_ms"] >= 0
    assert TEST_SECRET_KEY not in response.text

    _, kwargs = mock_cls.call_args
    assert kwargs["api_key"] == TEST_SECRET_KEY
    assert kwargs["http_options"].timeout == 8000
    mock_generate.assert_called_once()


def test_ai_health_authentication_error_401(client: TestClient) -> None:
    client.app.dependency_overrides[get_settings] = lambda: _make_settings()
    api_err = genai_errors.ClientError(
        401,
        {"error": {"status": "UNAUTHENTICATED", "message": f"Invalid key {TEST_SECRET_KEY}"}},
    )
    mock_generate = MagicMock(side_effect=api_err)
    mock_client = _mock_client_context(mock_generate)

    with patch("app.services.gemini_service.genai.Client", return_value=mock_client):
        response = client.get("/api/ai/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "authentication_error"
    assert TEST_SECRET_KEY not in response.text
    assert "Invalid key" not in response.text


def test_ai_health_authentication_error_invalid_key_400(client: TestClient) -> None:
    client.app.dependency_overrides[get_settings] = lambda: _make_settings()
    api_err = genai_errors.ClientError(
        400,
        {
            "error": {
                "status": "INVALID_ARGUMENT",
                "message": "API key not valid. Please pass a valid API key.",
            }
        },
    )
    mock_generate = MagicMock(side_effect=api_err)
    mock_client = _mock_client_context(mock_generate)

    with patch("app.services.gemini_service.genai.Client", return_value=mock_client):
        response = client.get("/api/ai/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "authentication_error"
    assert TEST_SECRET_KEY not in response.text


def test_ai_health_quota_exceeded(client: TestClient) -> None:
    client.app.dependency_overrides[get_settings] = lambda: _make_settings()
    api_err = genai_errors.ClientError(
        429,
        {
            "error": {
                "status": "RESOURCE_EXHAUSTED",
                "message": "Quota exceeded for internal-project-12345",
            }
        },
    )
    mock_generate = MagicMock(side_effect=api_err)
    mock_client = _mock_client_context(mock_generate)

    with patch("app.services.gemini_service.genai.Client", return_value=mock_client):
        response = client.get("/api/ai/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "quota_exceeded"
    assert "internal-project-12345" not in response.text
    assert TEST_SECRET_KEY not in response.text


def test_ai_health_provider_error_and_timeout(client: TestClient) -> None:
    client.app.dependency_overrides[get_settings] = lambda: _make_settings()

    # 1. Provider 503 error with sensitive detail that must not leak
    server_err = genai_errors.ServerError(
        503,
        {"error": {"status": "UNAVAILABLE", "message": "Internal upstream host secret-node-7"}},
    )
    mock_client_err = _mock_client_context(MagicMock(side_effect=server_err))
    with patch("app.services.gemini_service.genai.Client", return_value=mock_client_err):
        resp_503 = client.get("/api/ai/health")

    assert resp_503.status_code == 200
    assert resp_503.json()["status"] == "provider_error"
    assert "secret-node-7" not in resp_503.text
    assert TEST_SECRET_KEY not in resp_503.text

    # 2. Timeout exception
    mock_client_timeout = _mock_client_context(
        MagicMock(side_effect=httpx2.ReadTimeout("Request timed out"))
    )
    with patch("app.services.gemini_service.genai.Client", return_value=mock_client_timeout):
        resp_timeout = client.get("/api/ai/health")

    assert resp_timeout.status_code == 200
    assert resp_timeout.json()["status"] == "provider_error"
    assert "timed out" in resp_timeout.json()["message"].lower()
    assert TEST_SECRET_KEY not in resp_timeout.text

    # 3. Empty response from provider
    mock_client_empty = _mock_client_context(
        MagicMock(return_value=SimpleNamespace(text=None, candidates=[]))
    )
    with patch("app.services.gemini_service.genai.Client", return_value=mock_client_empty):
        resp_empty = client.get("/api/ai/health")

    assert resp_empty.status_code == 200
    assert resp_empty.json()["status"] == "provider_error"
