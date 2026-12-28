from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.permissions import require_roles
from app.database.connection import get_db
from app.models.clinic import User
from app.models.clinic_management import Appointment, Patient, PatientVisit
from app.schemas.clinic_management import VisitCreate, VisitUpdate


router = APIRouter(prefix="/visits", tags=["Patient Visits"])


@router.post("/", status_code=201)
def create_visit(payload: VisitCreate, user: User = Depends(require_roles("doctor")),
                 db: Session = Depends(get_db)):
    patient = db.get(Patient, payload.patient_id)
    if not patient or patient.clinic_id != user.clinic_id:
        raise HTTPException(status_code=404, detail="Patient not found")
    if payload.appointment_id:
        appointment = db.get(Appointment, payload.appointment_id)
        if (
            not appointment
            or appointment.clinic_id != user.clinic_id
            or appointment.patient_id != patient.id
            or appointment.doctor_id != user.id
        ):
            raise HTTPException(status_code=404, detail="Appointment not found")
    visit = PatientVisit(
        clinic_id=user.clinic_id,
        patient_id=patient.id,
        doctor_id=user.id,
        appointment_id=payload.appointment_id,
        created_by_id=user.id,
        visit_datetime=payload.visit_datetime or datetime.utcnow(),
        title=payload.title.strip(),
        symptoms=payload.symptoms,
        diagnoses=payload.diagnoses,
        prescriptions=payload.prescriptions,
        follow_up_instructions=payload.follow_up_instructions,
        follow_up_datetime=payload.follow_up_datetime,
        consultation_notes=payload.consultation_notes,
    )
    db.add(visit)
    db.commit()
    db.refresh(visit)
    if payload.follow_up_datetime:
        if payload.appointment_id:
            appointment = db.get(Appointment, payload.appointment_id)
            if appointment:
                from app.services.reminder_service import schedule_follow_up_reminder
                schedule_follow_up_reminder(db, appointment, payload.follow_up_datetime)
                db.commit()
    return {
        "id": visit.id, "patient_id": visit.patient_id,
        "appointment_id": visit.appointment_id,
        "visit_datetime": visit.visit_datetime,
        "title": visit.title,
        "symptoms": visit.symptoms,
        "diagnoses": visit.diagnoses,
        "prescriptions": visit.prescriptions,
        "follow_up_instructions": visit.follow_up_instructions,
        "consultation_notes": visit.consultation_notes,
    }


@router.put("/{visit_id}")
def update_visit(
    visit_id: int,
    payload: VisitUpdate,
    user: User = Depends(require_roles("doctor")),
    db: Session = Depends(get_db),
):
    visit = db.get(PatientVisit, visit_id)
    if not visit or visit.clinic_id != user.clinic_id or visit.doctor_id != user.id:
        raise HTTPException(status_code=404, detail="Visit not found")
    visit.title = payload.title.strip()
    visit.consultation_notes = payload.consultation_notes
    db.commit()
    db.refresh(visit)
    return {
        "id": visit.id, "patient_id": visit.patient_id,
        "appointment_id": visit.appointment_id,
        "visit_datetime": visit.visit_datetime,
        "title": visit.title,
        "symptoms": visit.symptoms,
        "diagnoses": visit.diagnoses,
        "prescriptions": visit.prescriptions,
        "follow_up_instructions": visit.follow_up_instructions,
        "consultation_notes": visit.consultation_notes,
    }


@router.get("/my")
def my_visits(user: User = Depends(require_roles("patient")), db: Session = Depends(get_db)):
    patient = db.scalar(
        select(Patient).where(Patient.clinic_id == user.clinic_id, Patient.user_id == user.id)
    )
    if not patient:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    visits = db.scalars(
        select(PatientVisit).where(
            PatientVisit.clinic_id == user.clinic_id,
            PatientVisit.patient_id == patient.id,
        ).order_by(PatientVisit.visit_datetime.desc()).limit(10)
    ).all()
    return [
        {"id": visit.id, "visit_datetime": visit.visit_datetime,
         "title": visit.title,
         "symptoms": visit.symptoms, "diagnoses": visit.diagnoses,
         "prescriptions": visit.prescriptions,
         "follow_up_instructions": visit.follow_up_instructions,
         "consultation_notes": visit.consultation_notes}
        for visit in visits
    ]
