def receptionist_response(message: str, context: dict) -> str:
    doctors = context.get("doctors", [])
    doctor_names = ", ".join(doctors) if doctors else "the clinic team"
    return (
        f"For this clinic, available doctors include {doctor_names}. "
        "I can explain booking and appointment options, but confirmed changes must be made through the appointment actions."
    )
