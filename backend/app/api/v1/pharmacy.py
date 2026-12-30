from collections import defaultdict
from datetime import datetime, time, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from app.core.permissions import require_role
from app.database.connection import get_db
from app.models.commerce import PrescriptionItem
from app.models.consultation import Consultation
from app.models.profiles import DoctorProfile, PatientProfile
from app.models.scheduling import Appointment
from app.models.user import User
from app.schemas.commerce import (
    PrescriptionCreate,
    PrescriptionGroup,
    PharmacyAnalytics,
    PrescriptionMedicineResponse,
    PrescriptionStatusUpdate,
)
from app.services.notifications import create_notification


router = APIRouter(tags=["Prescriptions and pharmacy"])
PRESCRIPTION_STATUSES = ("pending", "preparing", "dispensed")


def _prescription_rows(
    db: Session,
    *,
    statuses: tuple[str, ...] | None = None,
    search: str | None = None,
    patient_id: int | None = None,
):
    patient_user = aliased(User)
    doctor_user = aliased(User)
    query = (
        select(
            PrescriptionItem,
            Consultation,
            Appointment,
            PatientProfile,
            patient_user,
            DoctorProfile,
            doctor_user,
        )
        .join(Consultation, Consultation.id == PrescriptionItem.consultation_id)
        .join(Appointment, Appointment.id == Consultation.appointment_id)
        .join(PatientProfile, PatientProfile.id == Consultation.patient_id)
        .join(patient_user, patient_user.id == PatientProfile.user_id)
        .join(DoctorProfile, DoctorProfile.id == Consultation.doctor_id)
        .join(doctor_user, doctor_user.id == DoctorProfile.user_id)
    )
    if statuses is not None:
        query = query.where(PrescriptionItem.status.in_(statuses))
    if patient_id is not None:
        query = query.where(PrescriptionItem.consultation_id.in_(
            select(Consultation.id).where(Consultation.patient_id == patient_id)
        ))
    if search:
        term = f"%{search}%"
        query = query.where(or_(
            PrescriptionItem.medicine_name.ilike(term),
            Consultation.diagnosis.ilike(term),
            patient_user.full_name.ilike(term),
            patient_user.phone.ilike(term),
        ))
    return db.execute(
        query.order_by(
            Appointment.appointment_date,
            Appointment.start_time,
            PrescriptionItem.prescription_id,
        )
    ).all()


def _group_rows(rows) -> list[dict]:
    groups = {}
    for item, consultation, appointment, patient, patient_user, doctor, doctor_user in rows:
        group = groups.setdefault(consultation.id, {
            "consultation_id": consultation.id,
            "appointment_id": appointment.id,
            "patient_id": patient.id,
            "patient_name": patient_user.full_name,
            "patient_phone": patient_user.phone,
            "doctor_id": doctor.id,
            "doctor_name": doctor_user.full_name,
            "appointment_date": appointment.appointment_date,
            "start_time": appointment.start_time,
            "medicines": [],
        })
        group["medicines"].append(PrescriptionMedicineResponse.model_validate(item))
    return list(groups.values())


@router.get("/pharmacy/analytics", response_model=PharmacyAnalytics)
def pharmacy_analytics(
    days: int = Query(default=30, ge=1, le=90),
    _pharmacist: User = Depends(require_role("pharmacist")),
    db: Session = Depends(get_db),
):
    now = datetime.now()
    today = now.date()
    period_start = today - timedelta(days=days - 1)
    start_at = datetime.combine(period_start, time.min)
    week_start = period_start - timedelta(days=period_start.weekday())
    week_count = (today - week_start).days // 7 + 1
    buckets = {
        week_start + timedelta(weeks=offset): {"created": 0, "dispensed": 0}
        for offset in range(week_count)
    }

    status_counts = dict(db.execute(
        select(PrescriptionItem.status, func.count(PrescriptionItem.prescription_id))
        .where(PrescriptionItem.status.in_(("pending", "preparing")))
        .group_by(PrescriptionItem.status)
    ).all())
    dispensed_items = db.scalars(
        select(PrescriptionItem).where(
            PrescriptionItem.status == "dispensed",
            PrescriptionItem.dispensed_at >= start_at,
            PrescriptionItem.dispensed_at <= now,
        )
    ).all()
    for item in dispensed_items:
        item_week = item.dispensed_at.date() - timedelta(days=item.dispensed_at.weekday())
        buckets[item_week]["dispensed"] += 1

    top_medicines = defaultdict(int)
    for item in dispensed_items:
        top_medicines[item.medicine_name] += 1

    created_items = db.scalars(
        select(PrescriptionItem.created_at).where(
            PrescriptionItem.created_at >= start_at,
            PrescriptionItem.created_at <= now,
        )
    ).all()
    for created_at in created_items:
        item_week = created_at.date() - timedelta(days=created_at.weekday())
        buckets[item_week]["created"] += 1

    return {
        "pending": status_counts.get("pending", 0),
        "preparing": status_counts.get("preparing", 0),
        "dispensed": len(dispensed_items),
        "prescriptions_per_week": [
            {"week_start": start, **buckets[start]}
            for start in sorted(buckets)
        ],
        "top_medicines": [
            {"medicine_name": name, "count": count}
            for name, count in sorted(
                top_medicines.items(),
                key=lambda entry: (-entry[1], entry[0].lower()),
            )[:5]
        ],
    }


@router.post(
    "/consultations/{consultation_id}/prescriptions",
    response_model=list[PrescriptionMedicineResponse],
    status_code=status.HTTP_201_CREATED,
)
def issue_prescription(
    consultation_id: int,
    payload: PrescriptionCreate,
    user: User = Depends(require_role("doctor")),
    db: Session = Depends(get_db),
):
    doctor = db.scalar(select(DoctorProfile).where(DoctorProfile.user_id == user.id))
    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor profile not found")
    consultation = db.get(Consultation, consultation_id)
    if not consultation or consultation.doctor_id != doctor.id:
        raise HTTPException(status_code=404, detail="Consultation not found")
    if consultation.ended_at is None:
        raise HTTPException(status_code=409, detail="Complete the consultation before prescribing")

    now = datetime.now()
    items = [
        PrescriptionItem(
            consultation_id=consultation.id,
            medicine_name=medicine.medicine_name.strip(),
            strength=medicine.strength,
            dosage=medicine.dosage,
            duration_days=medicine.duration_days,
            instructions=medicine.instructions,
            status="pending",
            created_at=now,
        )
        for medicine in payload.items
    ]
    patient = db.get(PatientProfile, consultation.patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    db.add_all(items)
    create_notification(
        db,
        patient.user_id,
        "prescription",
        "Prescription issued",
        "Your doctor added a prescription to your consultation.",
    )
    db.commit()
    for item in items:
        db.refresh(item)
    return items


@router.get(
    "/patients/me/prescriptions",
    response_model=list[PrescriptionGroup],
)
def my_prescriptions(
    user: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    patient = db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
    if not patient:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    return _group_rows(_prescription_rows(db, patient_id=patient.id))


@router.get("/pharmacy/queue", response_model=list[PrescriptionGroup])
def pharmacy_queue(
    status_filter: Literal["pending", "preparing", "dispensed"] | None = Query(
        default=None,
        alias="status",
    ),
    search: str | None = Query(default=None, max_length=100),
    _pharmacist: User = Depends(require_role("pharmacist")),
    db: Session = Depends(get_db),
):
    statuses = (status_filter,) if status_filter else ("pending", "preparing")
    return _group_rows(_prescription_rows(db, statuses=statuses, search=search))


@router.get("/pharmacy/history", response_model=list[PrescriptionGroup])
def pharmacy_history(
    search: str | None = Query(default=None, max_length=100),
    _pharmacist: User = Depends(require_role("pharmacist")),
    db: Session = Depends(get_db),
):
    return _group_rows(
        _prescription_rows(db, statuses=("dispensed",), search=search)
    )


@router.patch(
    "/pharmacy/prescriptions/{prescription_id}/status",
    response_model=PrescriptionMedicineResponse,
)
def update_prescription_status(
    prescription_id: int,
    payload: PrescriptionStatusUpdate,
    user: User = Depends(require_role("pharmacist")),
    db: Session = Depends(get_db),
):
    item = db.get(PrescriptionItem, prescription_id)
    if not item:
        raise HTTPException(status_code=404, detail="Prescription item not found")
    if item.status == "dispensed" and payload.status != "dispensed":
        raise HTTPException(status_code=409, detail="Dispensed items cannot be reopened")

    item.status = payload.status
    item.pharmacist_notes = payload.pharmacist_notes
    if payload.status == "dispensed":
        item.dispensed_by = user.id
        item.dispensed_at = item.dispensed_at or datetime.now()
    else:
        item.dispensed_by = None
        item.dispensed_at = None
    db.commit()
    db.refresh(item)
    return item
