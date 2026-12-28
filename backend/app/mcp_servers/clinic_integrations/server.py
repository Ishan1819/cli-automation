import os
import smtplib
import sys
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from sqlalchemy import select


SERVER_DIRECTORY = Path(__file__).resolve().parent
BACKEND_DIRECTORY = SERVER_DIRECTORY.parents[3]
if str(BACKEND_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIRECTORY))
load_dotenv(SERVER_DIRECTORY / ".env")

from app.core.config import get_settings
from app.database.connection import SessionLocal
from app.models.clinic_management import GoogleCalendarConnection
from app.services.google_calendar_service import calendar_service as build_calendar_service


mcp = FastMCP(
    name="Clinic Integrations",
    host=os.getenv("MCP_HOST", "127.0.0.1"),
    port=int(os.getenv("MCP_PORT", "8011")),
    instructions=(
        "Tools for sending clinic email through Gmail SMTP and managing the clinic "
        "Google Calendar. Calendar writes require explicit user confirmation."
    ),
)

def _calendar_timezone() -> str:
    return get_settings().clinic_timezone


def _calendar_service():
    db = SessionLocal()
    try:
        connections = db.scalars(
            select(GoogleCalendarConnection).where(
                GoogleCalendarConnection.status == "connected"
            )
        ).all()
        if not connections:
            raise RuntimeError(
                "Connect Google Calendar from the doctor dashboard before using calendar tools."
            )
        if len(connections) > 1:
            raise RuntimeError(
                "Calendar tools need one connected clinic calendar; multiple clinics are connected."
            )
        return build_calendar_service(db, connections[0])
    finally:
        db.close()


def _parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return parsed


@mcp.tool(
    title="Send Gmail SMTP Email",
    description="Send a clinic email through Gmail SMTP. Requires a Gmail App Password.",
)
def gmail_send_email(to_email: str, subject: str, body: str) -> dict:
    smtp_server = os.getenv("SMTP_SERVER", "smtp.gmail.com")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_username = os.getenv("SMTP_USERNAME", "").strip()
    smtp_password = os.getenv("SMTP_PASSWORD", "").strip()
    email_from = os.getenv("EMAIL_FROM", smtp_username).strip()

    if not smtp_username or not smtp_password:
        raise RuntimeError("SMTP_USERNAME and SMTP_PASSWORD are required")
    if not to_email or not subject or not body:
        raise ValueError("to_email, subject and body are required")

    message = EmailMessage()
    message["From"] = email_from or smtp_username
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content(body)

    with smtplib.SMTP(smtp_server, smtp_port, timeout=30) as smtp:
        smtp.ehlo()
        smtp.starttls()
        smtp.login(smtp_username, smtp_password)
        smtp.send_message(message)

    return {"status": "sent", "to": to_email, "subject": subject}


@mcp.tool(
    title="Send Appointment Confirmation",
    description="Send an appointment confirmation email to a patient.",
)
def gmail_send_appointment_confirmation(
    to_email: str,
    patient_name: str,
    doctor_name: str,
    start_datetime: str,
    clinic_name: str = "Clinic",
) -> dict:
    body = (
        f"Hello {patient_name},\n\n"
        f"Your appointment at {clinic_name} is confirmed.\n"
        f"Doctor: {doctor_name}\n"
        f"Date and time: {start_datetime}\n\n"
        "Please contact the clinic if you need to reschedule."
    )
    return gmail_send_email(
        to_email,
        f"Appointment confirmed - {clinic_name}",
        body,
    )


@mcp.tool(
    title="Send Appointment Reminder",
    description="Send an upcoming appointment reminder email to a patient.",
)
def gmail_send_appointment_reminder(
    to_email: str,
    patient_name: str,
    doctor_name: str,
    start_datetime: str,
    clinic_name: str = "Clinic",
) -> dict:
    body = (
        f"Hello {patient_name},\n\n"
        f"This is a reminder for your appointment at {clinic_name}.\n"
        f"Doctor: {doctor_name}\n"
        f"Date and time: {start_datetime}\n\n"
        "Please arrive a few minutes early."
    )
    return gmail_send_email(
        to_email,
        f"Appointment reminder - {clinic_name}",
        body,
    )


@mcp.tool(
    title="List Google Calendar Events",
    description="List events from the configured Google Calendar.",
)
def google_calendar_list_events(
    time_min: str,
    time_max: str,
    calendar_id: str = "primary",
    max_results: int = 50,
) -> dict:
    if max_results < 1 or max_results > 250:
        raise ValueError("max_results must be between 1 and 250")
    start = _parse_datetime(time_min).isoformat()
    end = _parse_datetime(time_max).isoformat()
    service = _calendar_service()
    result = service.events().list(
        calendarId=calendar_id,
        timeMin=start,
        timeMax=end,
        maxResults=max_results,
        singleEvents=True,
        orderBy="startTime",
    ).execute()
    events = [
        {
            "id": event.get("id"),
            "summary": event.get("summary"),
            "description": event.get("description"),
            "start": event.get("start"),
            "end": event.get("end"),
            "status": event.get("status"),
            "htmlLink": event.get("htmlLink"),
        }
        for event in result.get("items", [])
    ]
    return {"calendar_id": calendar_id, "events": events}


@mcp.tool(
    title="Create Google Calendar Event",
    description="Create a Google Calendar appointment event.",
)
def google_calendar_create_event(
    summary: str,
    start_datetime: str,
    end_datetime: str,
    description: Optional[str] = None,
    attendee_emails: Optional[list[str]] = None,
    calendar_id: str = "primary",
) -> dict:
    start = _parse_datetime(start_datetime)
    end = _parse_datetime(end_datetime)
    if end <= start:
        raise ValueError("end_datetime must be after start_datetime")

    timezone = _calendar_timezone()
    event = {
        "summary": summary,
        "description": description or "",
        "start": {"dateTime": start.isoformat(), "timeZone": timezone},
        "end": {"dateTime": end.isoformat(), "timeZone": timezone},
    }
    if attendee_emails:
        event["attendees"] = [{"email": email} for email in attendee_emails]

    service = _calendar_service()
    created = service.events().insert(calendarId=calendar_id, body=event).execute()
    return {
        "id": created.get("id"),
        "summary": created.get("summary"),
        "start": created.get("start"),
        "end": created.get("end"),
        "htmlLink": created.get("htmlLink"),
        "status": created.get("status"),
    }


@mcp.tool(
    title="Update Google Calendar Event",
    description="Update a Google Calendar appointment event.",
)
def google_calendar_update_event(
    event_id: str,
    summary: Optional[str] = None,
    start_datetime: Optional[str] = None,
    end_datetime: Optional[str] = None,
    description: Optional[str] = None,
    calendar_id: str = "primary",
) -> dict:
    service = _calendar_service()
    event = service.events().get(calendarId=calendar_id, eventId=event_id).execute()
    if summary is not None:
        event["summary"] = summary
    if description is not None:
        event["description"] = description
    timezone = _calendar_timezone()
    if start_datetime is not None:
        event["start"] = {
            "dateTime": _parse_datetime(start_datetime).isoformat(),
            "timeZone": timezone,
        }
    if end_datetime is not None:
        event["end"] = {
            "dateTime": _parse_datetime(end_datetime).isoformat(),
            "timeZone": timezone,
        }
    updated = service.events().update(
        calendarId=calendar_id,
        eventId=event_id,
        body=event,
    ).execute()
    return {
        "id": updated.get("id"),
        "summary": updated.get("summary"),
        "start": updated.get("start"),
        "end": updated.get("end"),
        "htmlLink": updated.get("htmlLink"),
        "status": updated.get("status"),
    }


@mcp.tool(
    title="Delete Google Calendar Event",
    description="Cancel/delete a Google Calendar appointment event.",
)
def google_calendar_delete_event(event_id: str, calendar_id: str = "primary") -> dict:
    service = _calendar_service()
    service.events().delete(calendarId=calendar_id, eventId=event_id).execute()
    return {"status": "deleted", "event_id": event_id, "calendar_id": calendar_id}


@mcp.tool(
    title="Check Google Calendar Free/Busy",
    description="Check whether a time range is free for a calendar.",
)
def google_calendar_free_busy(
    time_min: str,
    time_max: str,
    calendar_id: str = "primary",
) -> dict:
    start = _parse_datetime(time_min).isoformat()
    end = _parse_datetime(time_max).isoformat()
    service = _calendar_service()
    result = service.events().list(
        calendarId=calendar_id,
        timeMin=start,
        timeMax=end,
        maxResults=2500,
        singleEvents=True,
        orderBy="startTime",
        fields="items(start,end,status,transparency)",
    ).execute()
    busy = [
        {"start": event["start"], "end": event["end"]}
        for event in result.get("items", [])
        if event.get("status") != "cancelled"
        and event.get("transparency") != "transparent"
        and event.get("start")
        and event.get("end")
    ]
    return {
        "calendar_id": calendar_id,
        "busy": busy,
    }


def main() -> None:
    transport = os.getenv("MCP_TRANSPORT", "stdio").lower()
    if transport not in ("stdio", "sse", "streamable-http"):
        raise RuntimeError("MCP_TRANSPORT must be stdio, sse or streamable-http")
    mcp.run(transport=transport)


if __name__ == "__main__":
    main()
