from app.integrations.mcp_client import call_mcp_tool


def send_confirmation_response(context: dict) -> str:
    appointment = context.get("next_appointment")
    if not context.get("email") or not appointment:
        return "I can send a confirmation only when you have a verified email and an upcoming appointment."
    try:
        call_mcp_tool(
            "gmail_send_appointment_confirmation",
            {
                "to_email": context["email"],
                "patient_name": context["patient_name"],
                "doctor_name": appointment["doctor_name"],
                "start_datetime": appointment["start_datetime"],
                "clinic_name": context["clinic_name"],
            },
        )
        return "Your appointment confirmation email has been sent."
    except RuntimeError as exc:
        return f"I couldn't send the confirmation email: {exc}"
