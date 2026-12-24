import hashlib
from types import SimpleNamespace
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.permissions import require_roles
from app.database.connection import get_db
from app.models.clinic import User
from app.models.clinic_management import (
    Appointment,
    Patient,
    WaitlistAudit,
    WaitlistEntry,
    WaitlistOffer,
)
from app.schemas.waitlist import WaitlistEmailResponse, WaitlistJoin
from app.services.waitlist_service import (
    accept_offer,
    audit,
    expire_pending_offers,
    notify_waitlist_offer,
    offer_next,
    patient_has_booked_appointment,
    waitlist_entry_has_no_active_booking,
)
from app.services.appointment_service import lock_doctor_schedule


router = APIRouter(prefix="/waitlist", tags=["Smart Waitlist"])


def current_patient(db: Session, user: User) -> Patient:
    patient = db.scalar(
        select(Patient).where(Patient.clinic_id == user.clinic_id, Patient.user_id == user.id)
    )
    if not patient:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    return patient


def active_waitlist_tiles(db: Session, clinic_id: int, patient_id: int) -> list[dict]:
    patient_entries = db.scalars(
        select(WaitlistEntry).where(
            WaitlistEntry.clinic_id == clinic_id,
            WaitlistEntry.patient_id == patient_id,
            WaitlistEntry.status.in_(("waiting", "offer_sent")),
            waitlist_entry_has_no_active_booking(),
        )
    ).all()
    tiles = []
    for entry in patient_entries:
        doctor = db.get(User, entry.doctor_id) if entry.doctor_id else None
        if not doctor:
            continue
        doctor_entries = db.scalars(
            select(WaitlistEntry).where(
                WaitlistEntry.clinic_id == clinic_id,
                WaitlistEntry.doctor_id == entry.doctor_id,
                WaitlistEntry.status.in_(("waiting", "offer_sent")),
                waitlist_entry_has_no_active_booking(),
            ).order_by(
                WaitlistEntry.priority,
                WaitlistEntry.created_at,
                WaitlistEntry.id,
            )
        ).all()
        tiles.append({
            "id": entry.id,
            "doctor_id": entry.doctor_id,
            "doctor_name": doctor.full_name,
            "status": entry.status,
            "queue_number": next(
                index for index, item in enumerate(doctor_entries, start=1)
                if item.id == entry.id
            ),
            "queue_size": len(doctor_entries),
        })
    return tiles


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
        if patient_has_booked_appointment(
            db, user.clinic_id, patient.id, payload.doctor_id
        ):
            raise HTTPException(
                status_code=409,
                detail="You already have a booked appointment with this doctor",
            )
    existing = db.scalar(
        select(WaitlistEntry).where(
            WaitlistEntry.clinic_id == user.clinic_id,
            WaitlistEntry.patient_id == patient.id,
            WaitlistEntry.doctor_id == payload.doctor_id,
        ).order_by(WaitlistEntry.id.desc()).limit(1)
    )
    if existing and existing.status in ("waiting", "offer_sent"):
        raise HTTPException(status_code=409, detail="You are already on this waitlist")
    if existing:
        entry = existing
        entry.duration_minutes = payload.duration_minutes
        entry.preferred_start_time = payload.preferred_start_time
        entry.preferred_end_time = payload.preferred_end_time
        entry.priority = payload.priority
        entry.status = "waiting"
    else:
        entry = WaitlistEntry(
            clinic_id=user.clinic_id,
            patient_id=patient.id,
            doctor_id=payload.doctor_id,
            duration_minutes=payload.duration_minutes,
            preferred_start_time=payload.preferred_start_time,
            preferred_end_time=payload.preferred_end_time,
            priority=payload.priority,
            status="waiting",
        )
        db.add(entry)
    db.flush()
    audit(db, user.clinic_id, patient.id, "joined", None, user.id,
          "Patient joined smart waitlist")
    db.commit()
    db.refresh(entry)
    tile = next(
        item for item in active_waitlist_tiles(db, user.clinic_id, patient.id)
        if item["id"] == entry.id
    )
    return tile


@router.post("/leave")
def leave_waitlist(user: User = Depends(require_roles("patient")), db: Session = Depends(get_db)):
    patient = current_patient(db, user)
    entries = db.scalars(
        select(WaitlistEntry).where(
            WaitlistEntry.clinic_id == user.clinic_id,
            WaitlistEntry.patient_id == patient.id,
            WaitlistEntry.status.in_(("waiting", "offer_sent")),
        )
    ).all()
    if not entries:
        raise HTTPException(status_code=404, detail="No active waitlist entry")
    next_offers = []
    for entry in entries:
        db.refresh(entry)
        offers = db.scalars(
            select(WaitlistOffer).where(
                WaitlistOffer.waitlist_entry_id == entry.id,
                WaitlistOffer.status == "offer_sent",
            )
        ).all()
        for offer in offers:
            lock_doctor_schedule(db, offer.clinic_id, offer.doctor_id)
            db.refresh(offer)
            if offer.status != "offer_sent":
                continue
            offer.status = "rejected"
            offer.resolved_at = datetime.utcnow()
            next_offer = offer_next(
                db, offer.clinic_id, offer.doctor_id, offer.slot_start, offer.slot_end
            )
            if next_offer:
                next_offers.append(next_offer)
        if entry.status != "booked":
            entry.status = "left"
        audit(db, user.clinic_id, patient.id, "left", None, user.id,
              "Patient left waitlist")
    db.commit()
    for offer in next_offers:
        notify_waitlist_offer(db, offer)
    return {"left": len(entries)}


@router.get("/offers")
def patient_offers(user: User = Depends(require_roles("patient")), db: Session = Depends(get_db)):
    new_offers = expire_pending_offers(db)
    db.commit()
    for offer in new_offers:
        notify_waitlist_offer(db, offer)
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
         "duration_minutes": offer.duration_minutes,
         "status": offer.status, "expires_at": offer.expires_at,
         "appointment_id": offer.appointment_id}
        for offer in offers
    ]


@router.get("/my")
def my_waitlists(user: User = Depends(require_roles("patient")), db: Session = Depends(get_db)):
    new_offers = expire_pending_offers(db)
    db.commit()
    for offer in new_offers:
        notify_waitlist_offer(db, offer)
    patient = current_patient(db, user)
    return active_waitlist_tiles(db, user.clinic_id, patient.id)


@router.post("/offers/{offer_id}/accept")
def accept_waitlist_offer(offer_id: int, user: User = Depends(require_roles("patient")),
                          db: Session = Depends(get_db)):
    appointment = accept_offer(db, offer_id, user)
    return {"status": "accepted", "appointment_id": appointment.id,
            "scheduled_start": appointment.scheduled_start}


@router.post("/email-response")
def respond_to_email_offer(payload: WaitlistEmailResponse, db: Session = Depends(get_db)):
    new_offers = expire_pending_offers(db)
    db.commit()
    for replacement in new_offers:
        notify_waitlist_offer(db, replacement)
    token_hash = hashlib.sha256(payload.token.encode()).hexdigest()
    offer = db.scalar(
        select(WaitlistOffer).where(WaitlistOffer.response_token_hash == token_hash)
    )
    if not offer:
        db.commit()
        raise HTTPException(status_code=404, detail="This appointment offer link is invalid")
    if offer.status == "accepted" and payload.action == "accept" and offer.appointment_id:
        appointment = db.get(Appointment, offer.appointment_id)
        return {
            "status": "accepted",
            "appointment_id": appointment.id if appointment else offer.appointment_id,
            "scheduled_start": appointment.scheduled_start if appointment else offer.slot_start,
        }
    if offer.status == "rejected" and payload.action == "decline":
        return {"status": "rejected"}
    if offer.status != "offer_sent" or offer.expires_at <= datetime.utcnow():
        db.commit()
        raise HTTPException(status_code=409, detail="This appointment offer has expired or was already answered")

    if payload.action == "accept":
        patient = db.get(Patient, offer.patient_id)
        account = db.get(User, patient.user_id) if patient else None
        if not patient or not account:
            db.rollback()
            raise HTTPException(status_code=404, detail="Patient account not found")
        appointment = accept_offer(
            db,
            offer.id,
            SimpleNamespace(id=account.id, clinic_id=offer.clinic_id),
        )
        return {
            "status": "accepted",
            "appointment_id": appointment.id,
            "scheduled_start": appointment.scheduled_start,
        }

    lock_doctor_schedule(db, offer.clinic_id, offer.doctor_id)
    db.refresh(offer)
    if offer.status == "rejected":
        db.commit()
        return {"status": "rejected"}
    if offer.status != "offer_sent":
        db.commit()
        raise HTTPException(status_code=409, detail="This appointment offer was already answered")
    offer.status = "rejected"
    offer.resolved_at = datetime.utcnow()
    entry = db.get(WaitlistEntry, offer.waitlist_entry_id)
    if entry:
        entry.status = "waiting"
    audit(
        db,
        offer.clinic_id,
        offer.patient_id,
        "rejected",
        offer.id,
        None,
        "Patient declined the appointment from the email offer",
    )
    next_offer = offer_next(
        db, offer.clinic_id, offer.doctor_id, offer.slot_start, offer.slot_end
    )
    db.commit()
    if next_offer:
        notify_waitlist_offer(db, next_offer)
    return {"status": "rejected"}


@router.post("/offers/{offer_id}/decline")
def decline_waitlist_offer(offer_id: int, user: User = Depends(require_roles("patient")),
                           db: Session = Depends(get_db)):
    replacements = expire_pending_offers(db)
    offer = db.get(WaitlistOffer, offer_id)
    if not offer:
        db.commit()
        for replacement in replacements:
            notify_waitlist_offer(db, replacement)
        raise HTTPException(status_code=404, detail="Waitlist offer not found")
    patient = current_patient(db, user)
    if offer.clinic_id != user.clinic_id or offer.patient_id != patient.id:
        raise HTTPException(status_code=403, detail="You cannot decline this offer")
    if offer.status != "offer_sent":
        db.commit()
        for replacement in replacements:
            notify_waitlist_offer(db, replacement)
        raise HTTPException(status_code=409, detail=f"Offer is already {offer.status}")
    lock_doctor_schedule(db, offer.clinic_id, offer.doctor_id)
    db.refresh(offer)
    if offer.status != "offer_sent":
        db.commit()
        for replacement in replacements:
            notify_waitlist_offer(db, replacement)
        raise HTTPException(status_code=409, detail=f"Offer is already {offer.status}")
    offer.status = "rejected"
    offer.resolved_at = datetime.utcnow()
    entry = db.get(WaitlistEntry, offer.waitlist_entry_id)
    if entry:
        entry.status = "waiting"
    audit(db, user.clinic_id, patient.id, "rejected", offer.id, user.id,
          "Patient declined the offered slot")
    next_offer = offer_next(db, offer.clinic_id, offer.doctor_id, offer.slot_start, offer.slot_end)
    db.commit()
    for replacement in replacements:
        notify_waitlist_offer(db, replacement)
    if next_offer:
        notify_waitlist_offer(db, next_offer)
    return {"status": "rejected"}


@router.post("/offers/expire")
def expire_offers(user: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    new_offers = expire_pending_offers(db)
    db.commit()
    for offer in new_offers:
        notify_waitlist_offer(db, offer)
    return {"status": "expired pending offers processed", "offers_sent": len(new_offers)}


@router.get("/stats")
def waitlist_stats(user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    new_offers = expire_pending_offers(db)
    db.commit()
    for offer in new_offers:
        notify_waitlist_offer(db, offer)
    active = len(db.scalars(
        select(WaitlistEntry).where(
            WaitlistEntry.clinic_id == user.clinic_id,
            WaitlistEntry.status.in_(("waiting", "offer_sent")),
            waitlist_entry_has_no_active_booking(),
        )
    ).all())
    pending = len(db.scalars(
        select(WaitlistOffer).where(
            WaitlistOffer.clinic_id == user.clinic_id,
            WaitlistOffer.status == "offer_sent",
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
