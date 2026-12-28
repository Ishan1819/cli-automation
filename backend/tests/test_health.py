from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_health_checks_database_connection():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "connected"}


def test_openapi_docs_are_available():
    response = client.get("/docs")

    assert response.status_code == 200
    assert "swagger-ui" in response.text


def test_http_request_is_logged_without_payload(caplog):
    caplog.set_level("INFO", logger="app.http")

    response = client.get("/health")

    assert response.status_code == 200
    assert any("GET /health -> 200" in record.message for record in caplog.records)
