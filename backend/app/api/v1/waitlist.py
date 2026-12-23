from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.permissions import require_roles
from app.database.connection import get_db
from app.models.clinic import User
from app.models.clinic_management import Patient, WaitlistAudit, WaitlistEntry, WaitlistOffer
from app.schemas.waitlist import WaitlistJoin
from app.services.waitlist_service import accept_offer, audit, expire_pending_offers, offer_next


router = APIRouter(prefix="/waitlist", tags=["Smart Waitlist"])


def current_patient(db: Session, user: User) -> Patient:
    patient = db.scalar(
        select(Patient).where(Patient.clinic_id == user.clinic_id, Patient.user_id == user.id)
    )
    if not patient:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    return patient


@router.post("/join")
def join_waitlist(payload: WaitlistJoin, user: User = Depends(require_roles("patient")),
                  db: Session = Depends(get_db)):
    patient = current_patient(db, user)
    if payload.preferred_start_time and payload.preferred_end_time:
        if payload.preferred_start_time >= payload.preferred_end_time:
            raise HTTPException(status_code=400, detail="Preferred start time must be before preferred end time")
    if payload.doctor_id:
        doctor = db.get(User, payload.doctor_id)
        if not doctor or doctor.clinic_id != user.clinic_id or doctor.role != "doctor":
            raise HTTPException(status_code=404, detail="Doctor not found")
    existing = db.scalar(
        select(WaitlistEntry).where(
            WaitlistEntry.clinic_id == user.clinic_id,
            WaitlistEntry.patient_id == patient.id,
            WaitlistEntry.doctor_id == payload.doctor_id,
            WaitlistEntry.status == "active",
        )
    )
    if existing:
        raise HTTPException(status_code=409, detail="You are already on this waitlist")
    entry = WaitlistEntry(
        clinic_id=user.clinic_id,
        patient_id=patient.id,
        doctor_id=payload.doctor_id,
        duration_minutes=payload.duration_minutes,
        preferred_start_time=payload.preferred_start_time,
        preferred_end_time=payload.preferred_end_time,
        priority=payload.priority,
        status="active",
    )
    db.add(entry)
    db.flush()
    audit(db, user.clinic_id, patient.id, "joined", None, user.id,
          "Patient joined smart waitlist")
    db.commit()
    db.refresh(entry)
    return {"id": entry.id, "status": entry.status, "priority": entry.priority}


@router.post("/leave")
def leave_waitlist(user: User = Depends(require_roles("patient")), db: Session = Depends(get_db)):
    patient = current_patient(db, user)
    entries = db.scalars(
        select(WaitlistEntry).where(
            WaitlistEntry.clinic_id == user.clinic_id,
            WaitlistEntry.patient_id == patient.id,
            WaitlistEntry.status == "active",
        )
    ).all()
    if not entries:
        raise HTTPException(status_code=404, detail="No active waitlist entry")
    for entry in entries:
        entry.status = "cancelled"
        audit(db, user.clinic_id, patient.id, "left", None, user.id,
              "Patient left waitlist")
    db.commit()
    return {"left": len(entries)}


@router.get("/offers")
def patient_offers(user: User = Depends(require_roles("patient")), db: Session = Depends(get_db)):
    expire_pending_offers(db)
    patient = current_patient(db, user)
    offers = db.scalars(
        select(WaitlistOffer).where(
            WaitlistOffer.clinic_id == user.clinic_id,
            WaitlistOffer.patient_id == patient.id,
        ).order_by(WaitlistOffer.offered_at.desc()).limit(50)
    ).all()
    return [
        {"id": offer.id, "doctor_id": offer.doctor_id,
         "slot_start": offer.slot_start, "slot_end": offer.slot_end,
         "status": offer.status, "expires_at": offer.expires_at,
         "appointment_id": offer.appointment_id}
        for offer in offers
    ]


@router.post("/offers/{offer_id}/accept")
def accept_waitlist_offer(offer_id: int, user: User = Depends(require_roles("patient")),
                          db: Session = Depends(get_db)):
    appointment = accept_offer(db, offer_id, user)
    return {"status": "accepted", "appointment_id": appointment.id,
            "scheduled_start": appointment.scheduled_start}


@router.post("/offers/{offer_id}/decline")
def decline_waitlist_offer(offer_id: int, user: User = Depends(require_roles("patient")),
                           db: Session = Depends(get_db)):
    expire_pending_offers(db)
    offer = db.get(WaitlistOffer, offer_id)
    if not offer:
        raise HTTPException(status_code=404, detail="Waitlist offer not found")
    patient = current_patient(db, user)
    if offer.clinic_id != user.clinic_id or offer.patient_id != patient.id:
        raise HTTPException(status_code=403, detail="You cannot decline this offer")
    if offer.status != "pending":
        raise HTTPException(status_code=409, detail=f"Offer is already {offer.status}")
    offer.status = "declined"
    offer.resolved_at = datetime.utcnow()
    audit(db, user.clinic_id, patient.id, "declined", offer.id, user.id,
          "Patient declined the offered slot")
    db.commit()
    offer_next(db, offer.clinic_id, offer.doctor_id, offer.slot_start, offer.slot_end)
    db.commit()
    return {"status": "declined"}


@router.post("/offers/expire")
def expire_offers(user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    expire_pending_offers(db)
    db.commit()
    return {"status": "expired pending offers processed"}


@router.get("/stats")
def waitlist_stats(user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    expire_pending_offers(db)
    active = len(db.scalars(
        select(WaitlistEntry).where(
            WaitlistEntry.clinic_id == user.clinic_id,
            WaitlistEntry.status == "active",
        )
    ).all())
    pending = len(db.scalars(
        select(WaitlistOffer).where(
            WaitlistOffer.clinic_id == user.clinic_id,
            WaitlistOffer.status == "pending",
        )
    ).all())
    converted = len(db.scalars(
        select(WaitlistOffer).where(
            WaitlistOffer.clinic_id == user.clinic_id,
            WaitlistOffer.status == "accepted",
        )
    ).all())
    actions = db.scalars(
        select(WaitlistAudit).where(WaitlistAudit.clinic_id == user.clinic_id)
        .order_by(WaitlistAudit.created_at.desc()).limit(50)
    ).all()
    return {
        "active_entries": active,
        "pending_offers": pending,
        "successful_conversions": converted,
        "audit": [
            {"action": item.action, "details": item.details,
             "patient_id": item.patient_id, "created_at": item.created_at}
            for item in actions
        ],
    }
