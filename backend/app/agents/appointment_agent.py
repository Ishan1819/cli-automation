from datetime import datetime, timedelta, timezone
from app.integrations.mcp_client import call_mcp_tool


def appointment_response(message: str, context: dict) -> str:
    appointments = context.get("appointments", [])
    if not appointments:
        return "You do not currently have any appointments. Use the booking form to select a doctor and available time."
    return (
        f"You have {len(appointments)} appointment record(s). "
        "For a change, open the appointment and use the cancel or reschedule action so the request is validated safely."
    )


def calendar_availability_response() -> str:
    start = datetime.now(timezone.utc)
    end = start + timedelta(days=7)
    try:
        result = call_mcp_tool(
            "google_calendar_free_busy",
            {
                "time_min": start.isoformat(),
                "time_max": end.isoformat(),
                "calendar_id": "primary",
            },
        )
    except RuntimeError as exc:
        return f"Google Calendar is unavailable: {exc}"

    busy_times = result.get("busy", []) if isinstance(result, dict) else []
    if not busy_times:
        return "Google Calendar shows no busy periods in the next 7 days. Use the booking form to reserve a clinic appointment."
    ranges = "; ".join(
        f"{period.get('start')} to {period.get('end')}"
        for period in busy_times[:10]
    )
    return f"Google Calendar busy periods in the next 7 days: {ranges}. Use the booking form to reserve a clinic appointment."
