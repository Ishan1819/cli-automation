from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.permissions import require_roles
from app.database.connection import get_db
from app.models.clinic import User
from app.models.clinic_management import Patient, PatientVisit
from app.schemas.clinic_management import PatientUpdate


router = APIRouter(prefix="/patients", tags=["Patients"])


def patient_for_user(db: Session, user: User) -> Patient:
    patient = db.scalar(
        select(Patient).where(Patient.clinic_id == user.clinic_id, Patient.user_id == user.id)
    )
    if not patient:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    return patient


@router.get("/me")
def get_my_profile(user: User = Depends(require_roles("patient")), db: Session = Depends(get_db)):
    patient = patient_for_user(db, user)
    return {
        "id": patient.id, "full_name": user.full_name, "email": user.email,
        "date_of_birth": patient.date_of_birth, "phone": patient.phone,
        "gender": patient.gender, "address": patient.address,
        "emergency_contact": patient.emergency_contact,
    }


@router.patch("/me")
def update_my_profile(payload: PatientUpdate, user: User = Depends(require_roles("patient")),
                      db: Session = Depends(get_db)):
    patient = patient_for_user(db, user)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(patient, field, value)
    db.commit()
    db.refresh(patient)
    return {"id": patient.id, "updated": True}


@router.get("/")
def list_patients(user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    rows = db.execute(
        select(Patient, User).join(User, User.id == Patient.user_id).where(Patient.clinic_id == user.clinic_id)
    ).all()
    return [
        {"id": patient.id, "full_name": account.full_name, "email": account.email,
         "phone": patient.phone, "date_of_birth": patient.date_of_birth,
         "gender": patient.gender, "created_at": patient.created_at}
        for patient, account in rows
    ]


@router.get("/{patient_id}")
def get_patient(patient_id: int, user: User = Depends(require_roles("doctor")),
                db: Session = Depends(get_db)):
    patient = db.get(Patient, patient_id)
    if not patient or patient.clinic_id != user.clinic_id:
        raise HTTPException(status_code=404, detail="Patient not found")
    account = db.get(User, patient.user_id)
    visits = db.scalars(
        select(PatientVisit).where(
            PatientVisit.clinic_id == user.clinic_id,
            PatientVisit.patient_id == patient_id,
        ).order_by(PatientVisit.visit_datetime.desc()).limit(10)
    ).all()
    return {
        "patient": {
            "id": patient.id, "full_name": account.full_name, "email": account.email,
            "phone": patient.phone, "date_of_birth": patient.date_of_birth,
            "gender": patient.gender, "address": patient.address,
            "emergency_contact": patient.emergency_contact,
        },
        "visits": [
            {"id": visit.id, "visit_datetime": visit.visit_datetime,
             "appointment_id": visit.appointment_id, "title": visit.title,
             "symptoms": visit.symptoms, "diagnoses": visit.diagnoses,
             "prescriptions": visit.prescriptions,
             "follow_up_instructions": visit.follow_up_instructions,
             "consultation_notes": visit.consultation_notes}
            for visit in visits
        ],
    }
