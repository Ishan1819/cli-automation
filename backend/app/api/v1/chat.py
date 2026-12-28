from datetime import datetime
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.agents.workflows import workflow
from app.core.permissions import require_roles
from app.database.connection import get_db
from app.models.clinic import User
from app.models.clinic import Clinic
from app.models.clinic_management import Appointment, ChatMessage, Patient, PatientVisit
from app.services.appointment_service import BOOKING_STATUSES
from app.schemas.chat import ChatRequest


router = APIRouter(prefix="/chat", tags=["AI Assistant"])


@router.post("/")
def chat(payload: ChatRequest, user: User = Depends(require_roles("patient")),
         db: Session = Depends(get_db)):
    patient = db.scalar(
        select(Patient).where(Patient.clinic_id == user.clinic_id, Patient.user_id == user.id)
    )
    if not patient:
        return {"reply": "Complete your patient profile before using clinic chat.", "agent_type": "patient"}

    appointments = db.scalars(
        select(Appointment).where(
            Appointment.clinic_id == user.clinic_id,
            Appointment.patient_id == patient.id,
            Appointment.status.in_(BOOKING_STATUSES),
            Appointment.scheduled_start >= datetime.now(),
        ).order_by(Appointment.scheduled_start.asc())
    ).all()
    doctors = db.scalars(
        select(User.full_name).where(
            User.clinic_id == user.clinic_id,
            User.role == "doctor",
            User.is_active == True,
        )
    ).all()
    latest_visit = db.scalar(
        select(PatientVisit).where(
            PatientVisit.clinic_id == user.clinic_id,
            PatientVisit.patient_id == patient.id,
        ).order_by(PatientVisit.visit_datetime.desc()).limit(1)
    )
    next_appointment = appointments[0] if appointments else None
    next_doctor = db.get(User, next_appointment.doctor_id) if next_appointment else None
    clinic = db.get(Clinic, user.clinic_id)

    context = {
        "upcoming_appointments": len(appointments),
        "appointments": [
            {"start": item.scheduled_start.isoformat(), "status": item.status}
            for item in appointments[:5]
        ],
        "doctors": list(doctors),
        "latest_visit_follow_up": latest_visit.follow_up_instructions if latest_visit else None,
        "email": user.email,
        "patient_name": user.full_name,
        "clinic_name": clinic.name if clinic else "Clinic",
        "next_appointment": {
            "start_datetime": next_appointment.scheduled_start.isoformat(),
            "doctor_name": next_doctor.full_name if next_doctor else "Clinic doctor",
        } if next_appointment else None,
    }
    result = workflow.invoke({"message": payload.message, "context": context})

    db.add(ChatMessage(
        clinic_id=user.clinic_id,
        user_id=user.id,
        role="patient",
        content=payload.message,
        agent_type=result["agent_type"],
    ))
    db.add(ChatMessage(
        clinic_id=user.clinic_id,
        user_id=user.id,
        role="assistant",
        content=result["reply"],
        agent_type=result["agent_type"],
    ))
    db.commit()
    return {"reply": result["reply"], "agent_type": result["agent_type"]}


@router.get("/history")
def history(user: User = Depends(require_roles("patient")), db: Session = Depends(get_db)):
    messages = db.scalars(
        select(ChatMessage).where(
            ChatMessage.clinic_id == user.clinic_id,
            ChatMessage.user_id == user.id,
        ).order_by(ChatMessage.created_at.asc()).limit(100)
    ).all()
    return [
        {"role": message.role, "content": message.content,
         "agent_type": message.agent_type, "created_at": message.created_at}
        for message in messages
    ]
