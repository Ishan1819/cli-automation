def patient_response(message: str, context: dict) -> str:
    appointment_count = context.get("upcoming_appointments", 0)
    return (
        "I can help you navigate appointments and understand your available clinic information. "
        f"You currently have {appointment_count} upcoming appointment(s). "
        "Use the appointment controls to book, cancel or reschedule; I cannot make clinical changes or give a diagnosis."
    )
