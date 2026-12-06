"""Integration tests for SENTINEL Phase 1 API endpoints."""

from fastapi.testclient import TestClient


def test_health_endpoint(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["database"] == "connected"
    assert "service" in data
    assert "version" in data
    assert "timestamp" in data


def test_create_investigation_with_website(client: TestClient) -> None:
    payload = {
        "company_name": "Anthropic",
        "website_url": "https://www.anthropic.com",
    }
    response = client.post("/api/investigations", json=payload)
    assert response.status_code == 201
    data = response.json()

    assert data["id"]
    assert data["company_name"] == "Anthropic"
    assert data["website_url"] == "https://www.anthropic.com"
    assert data["status"] == "pending"
    assert data["created_at"]
    assert data["updated_at"]
    assert data["evidence_records"] == []
    assert data["report"] is None


def test_create_investigation_without_website(client: TestClient) -> None:
    payload = {"company_name": "  Homingo Technologies  ", "website_url": "   "}
    response = client.post("/api/investigations", json=payload)
    assert response.status_code == 201
    data = response.json()

    assert data["company_name"] == "Homingo Technologies"
    assert data["website_url"] is None
    assert data["status"] == "pending"


def test_list_and_retrieve_investigations(client: TestClient) -> None:
    empty_list = client.get("/api/investigations")
    assert empty_list.status_code == 200
    assert empty_list.json() == {"items": [], "total": 0}

    first = client.post(
        "/api/investigations",
        json={"company_name": "Acme Corp", "website_url": "https://acme.example.com"},
    ).json()
    second = client.post(
        "/api/investigations",
        json={"company_name": "Globex Inc"},
    ).json()

    list_response = client.get("/api/investigations")
    assert list_response.status_code == 200
    list_data = list_response.json()
    assert list_data["total"] == 2
    assert len(list_data["items"]) == 2
    returned_ids = {item["id"] for item in list_data["items"]}
    assert returned_ids == {first["id"], second["id"]}

    detail_response = client.get(f"/api/investigations/{first['id']}")
    assert detail_response.status_code == 200
    detail = detail_response.json()
    assert detail["id"] == first["id"]
    assert detail["company_name"] == "Acme Corp"
    assert detail["website_url"] == "https://acme.example.com"
    assert detail["status"] == "pending"
    assert detail["evidence_records"] == []
    assert detail["report"] is None


def test_get_nonexistent_investigation_returns_structured_404(client: TestClient) -> None:
    response = client.get("/api/investigations/nonexistent-id-123")
    assert response.status_code == 404
    data = response.json()
    assert "error" in data
    assert data["error"]["code"] == "INVESTIGATION_NOT_FOUND"
    assert "nonexistent-id-123" in data["error"]["message"]


def test_invalid_request_handling(client: TestClient) -> None:
    # Missing required company_name
    missing_name = client.post("/api/investigations", json={"website_url": "https://example.com"})
    assert missing_name.status_code == 422
    assert missing_name.json()["error"]["code"] == "VALIDATION_ERROR"

    # Whitespace-only company_name
    blank_name = client.post("/api/investigations", json={"company_name": "   "})
    assert blank_name.status_code == 422
    assert blank_name.json()["error"]["code"] == "VALIDATION_ERROR"

    # Malformed website_url
    bad_url = client.post(
        "/api/investigations",
        json={"company_name": "Test Co", "website_url": "not-a-valid-url"},
    )
    assert bad_url.status_code == 422
    assert bad_url.json()["error"]["code"] == "VALIDATION_ERROR"

    # Unsupported URL scheme
    ftp_url = client.post(
        "/api/investigations",
        json={"company_name": "Test Co", "website_url": "ftp://example.com"},
    )
    assert ftp_url.status_code == 422
    assert ftp_url.json()["error"]["code"] == "VALIDATION_ERROR"


def test_delete_investigation_and_not_found(client: TestClient) -> None:
    created = client.post(
        "/api/investigations",
        json={"company_name": "DeleteMe Corp", "website_url": "https://deleteme.example.com"},
    )
    assert created.status_code == 201
    inv_id = created.json()["id"]

    delete_resp = client.delete(f"/api/investigations/{inv_id}")
    assert delete_resp.status_code == 204
    assert delete_resp.text == ""

    get_after = client.get(f"/api/investigations/{inv_id}")
    assert get_after.status_code == 404
    assert get_after.json()["error"]["code"] == "INVESTIGATION_NOT_FOUND"

    list_after = client.get("/api/investigations")
    assert list_after.status_code == 200
    assert list_after.json()["items"] == []

    missing_delete = client.delete(f"/api/investigations/{inv_id}")
    assert missing_delete.status_code == 404
    assert missing_delete.json()["error"]["code"] == "INVESTIGATION_NOT_FOUND"
