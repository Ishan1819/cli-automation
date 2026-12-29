from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.permissions import get_current_user, require_role
from app.database.connection import get_db
from app.models.consultation import Consultation
from app.models.commerce import PrescriptionItem
from app.models.profiles import DoctorProfile, PatientProfile
from app.models.scheduling import Appointment
from app.models.user import User
from app.schemas.consultations import (
    ConsultationComplete,
    ConsultationHistoryEntry,
    ConsultationResponse,
)
from app.services.appointment_notifications import schedule_feedback_notification
from app.services.billing import create_consultation_invoice


router = APIRouter(tags=["Consultations and history"])


def _doctor_profile(db: Session, user: User) -> DoctorProfile:
    doctor = db.scalar(select(DoctorProfile).where(DoctorProfile.user_id == user.id))
    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor profile not found")
    return doctor


def _consultation_history(
    db: Session,
    patient_id: int,
) -> list[dict]:
    records = db.execute(
        select(Consultation, Appointment)
        .join(Appointment, Appointment.id == Consultation.appointment_id)
        .where(
            Consultation.patient_id == patient_id,
            Consultation.ended_at.is_not(None),
        )
        .order_by(Consultation.started_at.desc(), Consultation.id.desc())
        .limit(10)
    ).all()
    consultation_ids = [consultation.id for consultation, _appointment in records]
    prescription_rows = db.scalars(
        select(PrescriptionItem)
        .where(PrescriptionItem.consultation_id.in_(consultation_ids))
        .order_by(PrescriptionItem.prescription_id)
    ).all() if consultation_ids else []
    prescriptions_by_consultation = {}
    for prescription in prescription_rows:
        prescriptions_by_consultation.setdefault(prescription.consultation_id, []).append({
            "prescription_id": prescription.prescription_id,
            "medicine_name": prescription.medicine_name,
            "strength": prescription.strength,
            "dosage": prescription.dosage,
            "duration_days": prescription.duration_days,
            "instructions": prescription.instructions,
            "status": prescription.status,
        })
    return [
        {
            "id": consultation.id,
            "appointment_id": appointment.id,
            "patient_id": consultation.patient_id,
            "doctor_id": consultation.doctor_id,
            "appointment_date": appointment.appointment_date,
            "start_time": appointment.start_time,
            "notes": consultation.notes,
            "diagnosis": consultation.diagnosis,
            "lab_recommendations": consultation.lab_recommendations,
            "follow_up_date": consultation.follow_up_date,
            "started_at": consultation.started_at,
            "ended_at": consultation.ended_at,
            "created_at": consultation.created_at,
            "prescriptions": prescriptions_by_consultation.get(consultation.id, []),
        }
        for consultation, appointment in records
    ]


@router.post(
    "/appointments/{appointment_id}/consultation/start",
    response_model=ConsultationResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_consultation(
    appointment_id: int,
    user: User = Depends(require_role("doctor")),
    db: Session = Depends(get_db),
):
    doctor = _doctor_profile(db, user)
    appointment = db.get(Appointment, appointment_id)
    if not appointment or appointment.doctor_id != doctor.id:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if appointment.status != "checked_in":
        raise HTTPException(
            status_code=409,
            detail="Appointment must be checked in before consultation",
        )
    existing = db.scalar(
        select(Consultation.id).where(Consultation.appointment_id == appointment.id)
    )
    if existing:
        raise HTTPException(status_code=409, detail="Consultation has already been started")

    now = datetime.now()
    consultation = Consultation(
        appointment_id=appointment.id,
        patient_id=appointment.patient_id,
        doctor_id=doctor.id,
        started_at=now,
        ended_at=None,
        created_at=now,
    )
    appointment.status = "in_consultation"
    db.add(consultation)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Consultation has already been started") from exc
    db.refresh(consultation)
    return consultation


@router.get(
    "/appointments/{appointment_id}/consultation",
    response_model=ConsultationResponse,
)
def get_appointment_consultation(
    appointment_id: int,
    user: User = Depends(require_role("doctor")),
    db: Session = Depends(get_db),
):
    doctor = _doctor_profile(db, user)
    appointment = db.get(Appointment, appointment_id)
    if not appointment or appointment.doctor_id != doctor.id:
        raise HTTPException(status_code=404, detail="Appointment not found")
    consultation = db.scalar(
        select(Consultation).where(
            Consultation.appointment_id == appointment.id,
            Consultation.doctor_id == doctor.id,
        )
    )
    if not consultation:
        raise HTTPException(status_code=404, detail="Consultation not found")
    return consultation


@router.put(
    "/appointments/{appointment_id}/consultation",
    response_model=ConsultationResponse,
)
def complete_consultation(
    appointment_id: int,
    payload: ConsultationComplete,
    user: User = Depends(require_role("doctor")),
    db: Session = Depends(get_db),
):
    doctor = _doctor_profile(db, user)
    appointment = db.get(Appointment, appointment_id)
    if not appointment or appointment.doctor_id != doctor.id:
        raise HTTPException(status_code=404, detail="Appointment not found")

    consultation = db.scalar(
        select(Consultation)
        .where(
            Consultation.appointment_id == appointment.id,
            Consultation.doctor_id == doctor.id,
        )
        .with_for_update()
    )
    if not consultation:
        raise HTTPException(status_code=404, detail="Consultation not found")
    if consultation.ended_at is not None or appointment.status != "in_consultation":
        raise HTTPException(status_code=409, detail="Consultation is already completed")

    consultation.notes = payload.notes
    consultation.diagnosis = payload.diagnosis
    consultation.lab_recommendations = payload.lab_recommendations
    consultation.follow_up_date = payload.follow_up_date
    consultation.ended_at = datetime.now()
    appointment.status = "completed"
    create_consultation_invoice(db, consultation, appointment)
    schedule_feedback_notification(db, appointment)
    db.commit()
    db.refresh(consultation)
    return consultation


@router.get(
    "/patients/me/history",
    response_model=list[ConsultationHistoryEntry],
)
def my_consultation_history(
    user: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    patient = db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
    if not patient:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    return _consultation_history(db, patient.id)


@router.get(
    "/patients/{patient_id}/history",
    response_model=list[ConsultationHistoryEntry],
)
def patient_consultation_history(
    patient_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.role == "patient":
        patient = db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
        if not patient:
            raise HTTPException(status_code=404, detail="Patient profile not found")
        if patient.id != patient_id:
            raise HTTPException(status_code=403, detail="You can only view your own history")
    elif user.role == "doctor":
        doctor = _doctor_profile(db, user)
        patient = db.get(PatientProfile, patient_id)
        if not patient:
            raise HTTPException(status_code=404, detail="Patient not found")
        has_seen_patient = db.scalar(
            select(Appointment.id).where(
                Appointment.doctor_id == doctor.id,
                Appointment.patient_id == patient_id,
            )
        )
        if not has_seen_patient:
            raise HTTPException(
                status_code=403,
                detail="You can only view history for your patients",
            )
    else:
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    return _consultation_history(db, patient_id)
