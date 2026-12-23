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
