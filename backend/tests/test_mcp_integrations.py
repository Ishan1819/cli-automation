import os
import sys
from pathlib import Path

from unittest.mock import patch


SERVER_DIRECTORY = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "mcp_servers"
    / "clinic_integrations"
)
sys.path.insert(0, str(SERVER_DIRECTORY))

import server
from app.agents.appointment_agent import calendar_availability_response
from app.agents.reminder_agent import send_confirmation_response
from app.agents.workflows import route_request


def test_mcp_tools_are_registered():
    names = [tool.name for tool in server.mcp._tool_manager.list_tools()]
    assert "gmail_send_email" in names
    assert "google_calendar_create_event" in names
    assert "google_calendar_free_busy" in names


def test_gmail_tool_requires_credentials():
    with patch.dict(os.environ, {"SMTP_USERNAME": "", "SMTP_PASSWORD": ""}, clear=False):
        try:
            server.gmail_send_email("patient@example.com", "Test", "Test body")
        except RuntimeError as exc:
            assert "SMTP_USERNAME" in str(exc)
        else:
            raise AssertionError("Expected missing SMTP credentials to raise")


def test_calendar_service_uses_dashboard_connection(monkeypatch):
    connection = object()
    expected_service = object()

    class QueryResult:
        def all(self):
            return [connection]

    class FakeDatabase:
        closed = False

        def scalars(self, _query):
            return QueryResult()

        def close(self):
            self.closed = True

    db = FakeDatabase()
    monkeypatch.setattr(server, "SessionLocal", lambda: db)
    monkeypatch.setattr(
        server,
        "build_calendar_service",
        lambda session, saved_connection: (
            expected_service
            if session is db and saved_connection is connection
            else None
        ),
    )

    assert server._calendar_service() is expected_service
    assert db.closed


def test_calendar_availability_uses_events_scope(monkeypatch):
    class FakeRequest:
        def execute(self):
            return {
                "items": [
                    {
                        "start": {"dateTime": "2026-12-24T09:00:00+05:30"},
                        "end": {"dateTime": "2026-12-24T09:30:00+05:30"},
                    },
                    {
                        "start": {"dateTime": "2026-12-24T10:00:00+05:30"},
                        "end": {"dateTime": "2026-12-24T10:30:00+05:30"},
                        "transparency": "transparent",
                    },
                    {
                        "start": {"dateTime": "2026-12-24T11:00:00+05:30"},
                        "end": {"dateTime": "2026-12-24T11:30:00+05:30"},
                        "status": "cancelled",
                    },
                ]
            }

    class FakeEvents:
        def list(self, **kwargs):
            assert kwargs["maxResults"] == 2500
            assert kwargs["singleEvents"] is True
            return FakeRequest()

    class FakeService:
        def events(self):
            return FakeEvents()

    monkeypatch.setattr(server, "_calendar_service", FakeService)

    result = server.google_calendar_free_busy(
        "2026-12-24T00:00:00Z",
        "2026-12-25T00:00:00Z",
    )

    assert result["busy"] == [{
        "start": {"dateTime": "2026-12-24T09:00:00+05:30"},
        "end": {"dateTime": "2026-12-24T09:30:00+05:30"},
    }]


def test_appointment_agent_uses_calendar_mcp(monkeypatch):
    calls = []

    def fake_call(tool_name, arguments):
        calls.append((tool_name, arguments))
        return {"busy": [{"start": "2026-12-23T09:00:00Z", "end": "2026-12-23T09:30:00Z"}]}

    monkeypatch.setattr("app.agents.appointment_agent.call_mcp_tool", fake_call)
    reply = calendar_availability_response()
    assert calls[0][0] == "google_calendar_free_busy"
    assert "2026-12-23T09:00:00Z" in reply


def test_reminder_agent_uses_gmail_mcp(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "app.agents.reminder_agent.call_mcp_tool",
        lambda name, arguments: calls.append((name, arguments)),
    )
    reply = send_confirmation_response({
        "email": "patient@example.com",
        "patient_name": "Test Patient",
        "clinic_name": "Test Clinic",
        "next_appointment": {
            "doctor_name": "Dr Test",
            "start_datetime": "2027-01-15T10:00:00",
        },
    })
    assert reply == "Your appointment confirmation email has been sent."
    assert calls[0][0] == "gmail_send_appointment_confirmation"
    assert calls[0][1]["to_email"] == "patient@example.com"


def test_workflow_routes_calendar_questions_to_calendar_agent():
    assert route_request({"message": "check calendar availability"})["route"] == "calendar"
