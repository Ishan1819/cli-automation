from datetime import datetime, timedelta
from sqlalchemy import and_, select
from sqlalchemy.orm import Session
from fastapi import HTTPException
from app.core.config import get_settings
from app.models.clinic_management import (
    Appointment,
    Patient,
    WaitlistAudit,
    WaitlistEntry,
    WaitlistOffer,
)


def audit(db: Session, clinic_id: int, patient_id: int, action: str,
          offer_id: int | None, actor_user_id: int | None, details: str | None = None) -> None:
    db.add(WaitlistAudit(
        clinic_id=clinic_id,
        patient_id=patient_id,
        offer_id=offer_id,
        action=action,
        details=details,
        actor_user_id=actor_user_id,
    ))


def expire_pending_offers(db: Session) -> None:
    now = datetime.utcnow()
    pending = db.scalars(
        select(WaitlistOffer).where(
            WaitlistOffer.status == "pending",
            WaitlistOffer.expires_at <= now,
        )
    ).all()
    for offer in pending:
        offer.status = "expired"
        offer.resolved_at = now
        audit(db, offer.clinic_id, offer.patient_id, "expired", offer.id, None,
              "Offer response window expired")
        db.flush()
        offer_next(db, offer.clinic_id, offer.doctor_id, offer.slot_start, offer.slot_end)


def eligible_entries(db: Session, clinic_id: int, doctor_id: int,
                     slot_start: datetime, slot_end: datetime) -> list[WaitlistEntry]:
    duration = int((slot_end - slot_start).total_seconds() / 60)
    entries = db.scalars(
        select(WaitlistEntry).where(
            WaitlistEntry.clinic_id == clinic_id,
            WaitlistEntry.status == "active",
            WaitlistEntry.duration_minutes <= duration,
            (WaitlistEntry.doctor_id.is_(None)) | (WaitlistEntry.doctor_id == doctor_id),
        )
    ).all()
    eligible = []
    for entry in entries:
        if entry.preferred_start_time and slot_start.time() < entry.preferred_start_time:
            continue
        if entry.preferred_end_time and slot_start.time() >= entry.preferred_end_time:
            continue
        if db.scalar(
            select(Appointment).where(
                Appointment.clinic_id == clinic_id,
                Appointment.patient_id == entry.patient_id,
                Appointment.status == "scheduled",
                Appointment.scheduled_start < slot_end,
                Appointment.scheduled_end > slot_start,
            )
        ):
            continue
        if db.scalar(
            select(WaitlistOffer).where(
                WaitlistOffer.clinic_id == clinic_id,
                WaitlistOffer.patient_id == entry.patient_id,
                WaitlistOffer.slot_start == slot_start,
                WaitlistOffer.slot_end == slot_end,
                WaitlistOffer.status != "expired",
            )
        ):
            continue
        eligible.append(entry)

    eligible.sort(key=lambda entry: (
        0 if entry.doctor_id == doctor_id else 1,
        entry.priority,
        entry.created_at,
        entry.id,
    ))
    return eligible


def offer_next(db: Session, clinic_id: int, doctor_id: int,
               slot_start: datetime, slot_end: datetime) -> WaitlistOffer | None:
    expire_pending_offers(db)
    occupied = db.scalar(
        select(Appointment).where(
            Appointment.clinic_id == clinic_id,
            Appointment.doctor_id == doctor_id,
            Appointment.status == "scheduled",
            Appointment.scheduled_start == slot_start,
        )
    )
    if occupied:
        return None

    for entry in eligible_entries(db, clinic_id, doctor_id, slot_start, slot_end):
        key = f"slot-{doctor_id}-{slot_start.isoformat()}-{entry.id}"
        existing = db.scalar(select(WaitlistOffer).where(WaitlistOffer.idempotency_key == key))
        if existing:
            continue
        offer = WaitlistOffer(
            clinic_id=clinic_id,
            waitlist_entry_id=entry.id,
            patient_id=entry.patient_id,
            doctor_id=doctor_id,
            slot_start=slot_start,
            slot_end=slot_end,
            status="pending",
            expires_at=datetime.utcnow() + timedelta(minutes=30),
            idempotency_key=key,
        )
        db.add(offer)
        db.flush()
        audit(db, clinic_id, entry.patient_id, "offered", offer.id, None,
              f"Offered slot {slot_start.isoformat()} to highest-priority eligible patient")
        db.commit()
        return offer
    return None


def accept_offer(db: Session, offer_id: int, user, reason: str | None = None) -> Appointment:
    expire_pending_offers(db)
    offer = db.get(WaitlistOffer, offer_id)
    if not offer:
        raise HTTPException(status_code=404, detail="Waitlist offer not found")
    patient = db.get(Patient, offer.patient_id)
    if not patient or patient.clinic_id != user.clinic_id or patient.user_id != user.id:
        raise HTTPException(status_code=403, detail="You cannot accept this offer")
    if offer.status != "pending":
        raise HTTPException(status_code=409, detail=f"Offer is already {offer.status}")
    if offer.expires_at <= datetime.utcnow():
        db.commit()
        raise HTTPException(status_code=410, detail="Offer has expired")

    occupied = db.scalar(
        select(Appointment).where(
            Appointment.clinic_id == offer.clinic_id,
            Appointment.doctor_id == offer.doctor_id,
            Appointment.status == "scheduled",
            Appointment.scheduled_start == offer.slot_start,
        )
    )
    if occupied:
        offer.status = "superseded"
        offer.resolved_at = datetime.utcnow()
        audit(db, offer.clinic_id, offer.patient_id, "superseded", offer.id, user.id,
              "Slot became occupied before acceptance")
        db.commit()
        raise HTTPException(status_code=409, detail="Slot is no longer available")

    appointment = Appointment(
        clinic_id=offer.clinic_id,
        patient_id=offer.patient_id,
        doctor_id=offer.doctor_id,
        scheduled_start=offer.slot_start,
        scheduled_end=offer.slot_end,
        duration_minutes=int((offer.slot_end - offer.slot_start).total_seconds() / 60),
        status="scheduled",
        reason=reason or "Waitlist conversion",
    )
    try:
        db.add(appointment)
        db.flush()
        offer.appointment_id = appointment.id
        offer.status = "accepted"
        offer.resolved_at = datetime.utcnow()
        entry = db.get(WaitlistEntry, offer.waitlist_entry_id)
        if entry:
            entry.status = "converted"
        audit(db, offer.clinic_id, offer.patient_id, "accepted", offer.id, user.id,
              "Patient accepted and slot was reserved")
        from app.services.reminder_service import schedule_appointment_reminders
        schedule_appointment_reminders(db, appointment)
        db.commit()
        db.refresh(appointment)
        return appointment
    except Exception:
        db.rollback()
        raise HTTPException(status_code=409, detail="Slot was just reserved")
