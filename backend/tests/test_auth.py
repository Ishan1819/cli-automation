from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_health():
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_chat_requires_authentication():
    response = client.post("/api/v1/chat/", json={"message": "I need to book an appointment"})
    assert response.status_code in (401, 403)


def test_waitlist_requires_authentication():
    response = client.get("/api/v1/waitlist/stats")
    assert response.status_code in (401, 403)


def test_reminder_routes_require_authentication():
    response = client.get("/api/v1/reminders/my")
    assert response.status_code in (401, 403)


def test_reports_require_doctor_role():
    response = client.get("/api/v1/reports/daily")
    assert response.status_code in (401, 403)
