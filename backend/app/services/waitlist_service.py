import hashlib
import html
import logging
import secrets
import smtplib
from datetime import datetime, timedelta
from urllib.parse import urlencode
from sqlalchemy import select
from sqlalchemy.orm import Session
from fastapi import HTTPException
from app.core.config import get_settings
from app.models.clinic import User
from app.models.clinic_management import (
    Appointment,
    Patient,
    WaitlistAudit,
    WaitlistEntry,
    WaitlistOffer,
)
from app.services.appointment_service import (
    BOOKING_STATUSES,
    OCCUPYING_STATUSES,
    finalize_appointment,
    lock_doctor_schedule,
    lock_patient_schedule,
    validate_slot,
    validate_patient_slot,
)
from app.services.notification_service import notification_provider

logger = logging.getLogger(__name__)


def patient_has_booked_appointment(
    db: Session,
    clinic_id: int,
    patient_id: int,
    doctor_id: int,
) -> bool:
    return db.scalar(
        select(Appointment.id).where(
            Appointment.clinic_id == clinic_id,
            Appointment.patient_id == patient_id,
            Appointment.doctor_id == doctor_id,
            Appointment.status.in_(BOOKING_STATUSES),
            Appointment.scheduled_end > datetime.now(),
        ).limit(1)
    ) is not None


def waitlist_entry_has_no_active_booking():
    return ~select(Appointment.id).where(
        Appointment.clinic_id == WaitlistEntry.clinic_id,
        Appointment.patient_id == WaitlistEntry.patient_id,
        Appointment.doctor_id == WaitlistEntry.doctor_id,
        Appointment.status.in_(BOOKING_STATUSES),
        Appointment.scheduled_end > datetime.now(),
    ).exists()


def audit(
    db: Session,
    clinic_id: int,
    patient_id: int,
    action: str,
    offer_id: int | None,
    actor_user_id: int | None,
    details: str | None = None,
    appointment_id: int | None = None,
) -> None:
    db.add(WaitlistAudit(
        clinic_id=clinic_id,
        patient_id=patient_id,
        offer_id=offer_id,
        appointment_id=appointment_id,
        action=action,
        details=details,
        actor_user_id=actor_user_id,
    ))


def notify_waitlist_offer(db: Session, offer: WaitlistOffer) -> str:
    patient = db.get(Patient, offer.patient_id)
    account = db.get(User, patient.user_id) if patient else None
    doctor = db.get(User, offer.doctor_id)
    if not account or not doctor:
        logger.error("Waitlist offer notification could not be prepared (offer_id=%s)", offer.id)
        return "failed"
    response_token = getattr(offer, "_email_response_token", None)
    if not response_token:
        logger.error("Waitlist response link is unavailable (offer_id=%s)", offer.id)
        return "failed"
    response_base = f"{get_settings().frontend_url.rstrip('/')}/waitlist/respond"
    accept_url = f"{response_base}?{urlencode({'token': response_token, 'action': 'accept'})}"
    decline_url = f"{response_base}?{urlencode({'token': response_token, 'action': 'decline'})}"
    slot_label = offer.slot_start.strftime("%A, %B %d, %Y at %I:%M %p")
    body = (
        f"Hello {account.full_name},\n\n"
        f"An appointment slot with {doctor.full_name} is available on "
        f"{slot_label} "
        f"for {offer.duration_minutes} minutes.\n"
        f"Accept: {accept_url}\n"
        f"Decline: {decline_url}\n"
        f"Please respond before {offer.expires_at.strftime('%I:%M %p')}."
    )
    html_body = (
        f"<p>Hello {html.escape(account.full_name)},</p>"
        f"<p>An appointment with <strong>{html.escape(doctor.full_name)}</strong> "
        f"is available for {html.escape(slot_label)}.</p>"
        "<p>Would you like to take this appointment?</p>"
        f'<p><a href="{html.escape(accept_url, quote=True)}" '
        'style="display:inline-block;padding:12px 22px;background:#167f76;color:#fff;'
        'border-radius:6px;text-decoration:none;font-weight:bold">Yes, book it</a>'
        f'&nbsp;&nbsp;<a href="{html.escape(decline_url, quote=True)}" '
        'style="display:inline-block;padding:12px 22px;background:#f1f3f1;color:#34443a;'
        'border-radius:6px;text-decoration:none;font-weight:bold">No, decline</a></p>'
        f"<p>Please respond by {offer.expires_at.strftime('%I:%M %p')}.</p>"
    )
    try:
        notification_provider.send_email(
            account.email,
            "An earlier clinic appointment is available",
            body,
            html_body,
        )
        return "sent"
    except (RuntimeError, smtplib.SMTPException, OSError) as exc:
        logger.error(
            "Waitlist offer notification failed (offer_id=%s, error_type=%s, smtp_code=%s)",
            offer.id,
            type(exc).__name__,
            getattr(exc, "smtp_code", None),
        )
        return "pending_retry"


def eligible_entries(
    db: Session,
    clinic_id: int,
    doctor_id: int,
    slot_start: datetime,
    slot_end: datetime,
) -> list[WaitlistEntry]:
    duration = int((slot_end - slot_start).total_seconds() / 60)
    entries = db.scalars(
        select(WaitlistEntry).where(
            WaitlistEntry.clinic_id == clinic_id,
            WaitlistEntry.status == "waiting",
            WaitlistEntry.duration_minutes <= duration,
            (WaitlistEntry.doctor_id.is_(None)) | (WaitlistEntry.doctor_id == doctor_id),
        )
    ).all()
    eligible = []
    for entry in entries:
        if entry.doctor_id and patient_has_booked_appointment(
            db, clinic_id, entry.patient_id, doctor_id
        ):
            continue
        if entry.preferred_start_time and slot_start.time() < entry.preferred_start_time:
            continue
        appointment_end = slot_start + timedelta(minutes=entry.duration_minutes)
        if entry.preferred_end_time and appointment_end.time() > entry.preferred_end_time:
            continue
        if db.scalar(
            select(Appointment).where(
                Appointment.clinic_id == clinic_id,
                Appointment.patient_id == entry.patient_id,
                Appointment.status.in_(OCCUPYING_STATUSES),
                Appointment.scheduled_start < slot_end,
                Appointment.scheduled_end > slot_start,
            )
        ):
            continue
        if db.scalar(
            select(WaitlistOffer).where(
                WaitlistOffer.clinic_id == clinic_id,
                WaitlistOffer.patient_id == entry.patient_id,
                WaitlistOffer.status == "offer_sent",
                WaitlistOffer.expires_at > datetime.utcnow(),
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


def _offer_next(
    db: Session,
    clinic_id: int,
    doctor_id: int,
    slot_start: datetime,
    slot_end: datetime,
) -> WaitlistOffer | None:
    lock_doctor_schedule(db, clinic_id, doctor_id)
    db.flush()
    if slot_start <= datetime.now():
        return None
    if db.scalar(
        select(Appointment).where(
            Appointment.clinic_id == clinic_id,
            Appointment.doctor_id == doctor_id,
            Appointment.status.in_(OCCUPYING_STATUSES),
            Appointment.scheduled_start < slot_end,
            Appointment.scheduled_end > slot_start,
        )
    ):
        return None
    if db.scalar(
        select(WaitlistOffer).where(
            WaitlistOffer.clinic_id == clinic_id,
            WaitlistOffer.doctor_id == doctor_id,
            WaitlistOffer.status == "offer_sent",
            WaitlistOffer.expires_at > datetime.utcnow(),
            WaitlistOffer.slot_start < slot_end,
            WaitlistOffer.slot_end > slot_start,
        )
    ):
        return None

    for entry in eligible_entries(db, clinic_id, doctor_id, slot_start, slot_end):
        key = f"slot-{clinic_id}-{doctor_id}-{slot_start.isoformat()}-{entry.id}"
        if db.scalar(select(WaitlistOffer).where(WaitlistOffer.idempotency_key == key)):
            continue
        settings = get_settings()
        offer = WaitlistOffer(
            clinic_id=clinic_id,
            waitlist_entry_id=entry.id,
            patient_id=entry.patient_id,
            doctor_id=doctor_id,
            slot_start=slot_start,
            slot_end=slot_end,
            duration_minutes=entry.duration_minutes,
            status="offer_sent",
            response_token_hash=None,
            expires_at=datetime.utcnow() + timedelta(
                minutes=settings.waitlist_offer_window_minutes
            ),
            idempotency_key=key,
        )
        response_token = secrets.token_urlsafe(32)
        offer.response_token_hash = hashlib.sha256(response_token.encode()).hexdigest()
        offer._email_response_token = response_token
        db.add(offer)
        entry.status = "offer_sent"
        db.flush()
        audit(
            db,
            clinic_id,
            entry.patient_id,
            "offer_sent",
            offer.id,
            None,
            f"Offered slot {slot_start.isoformat()} to the next eligible patient",
        )
        db.flush()
        return offer
    return None


def offer_next(
    db: Session,
    clinic_id: int,
    doctor_id: int,
    slot_start: datetime,
    slot_end: datetime,
) -> WaitlistOffer | None:
    lock_doctor_schedule(db, clinic_id, doctor_id)
    return _offer_next(db, clinic_id, doctor_id, slot_start, slot_end)


def expire_pending_offers(db: Session) -> list[WaitlistOffer]:
    now = datetime.utcnow()
    pending = db.scalars(
        select(WaitlistOffer).where(
            WaitlistOffer.status == "offer_sent",
            WaitlistOffer.expires_at <= now,
        )
    ).all()
    released_slots = []
    for offer in pending:
        lock_doctor_schedule(db, offer.clinic_id, offer.doctor_id)
        lock_patient_schedule(db, offer.clinic_id, offer.patient_id)
        db.refresh(offer)
        if offer.status != "offer_sent" or offer.expires_at > now:
            continue
        offer.status = "expired"
        offer.resolved_at = now
        entry = db.get(WaitlistEntry, offer.waitlist_entry_id)
        if entry and entry.status == "offer_sent":
            entry.status = "waiting"
        audit(
            db,
            offer.clinic_id,
            offer.patient_id,
            "expired",
            offer.id,
            None,
            "Offer response window expired",
        )
        released_slots.append((offer.clinic_id, offer.doctor_id, offer.slot_start, offer.slot_end))
    db.flush()

    new_offers = []
    seen_slots = set()
    for clinic_id, doctor_id, slot_start, slot_end in released_slots:
        key = (clinic_id, doctor_id, slot_start, slot_end)
        if key in seen_slots:
            continue
        seen_slots.add(key)
        replacement = _offer_next(db, clinic_id, doctor_id, slot_start, slot_end)
        if replacement:
            new_offers.append(replacement)
    return new_offers


def accept_offer(db: Session, offer_id: int, user, reason: str | None = None) -> Appointment:
    new_offers = expire_pending_offers(db)
    offer = db.get(WaitlistOffer, offer_id)
    if not offer:
        db.commit()
        raise HTTPException(status_code=404, detail="Waitlist offer not found")
    patient = db.get(Patient, offer.patient_id)
    if not patient or patient.clinic_id != user.clinic_id or patient.user_id != user.id:
        db.rollback()
        raise HTTPException(status_code=403, detail="You cannot accept this offer")
    if offer.status == "accepted" and offer.appointment_id:
        appointment = db.get(Appointment, offer.appointment_id)
        db.commit()
        for replacement in new_offers:
            notify_waitlist_offer(db, replacement)
        return appointment
    if offer.status != "offer_sent":
        db.commit()
        for replacement in new_offers:
            notify_waitlist_offer(db, replacement)
        raise HTTPException(status_code=409, detail=f"Offer is already {offer.status}")

    lock_doctor_schedule(db, offer.clinic_id, offer.doctor_id)
    db.refresh(offer)
    if offer.status == "accepted" and offer.appointment_id:
        appointment = db.get(Appointment, offer.appointment_id)
        db.commit()
        for replacement in new_offers:
            notify_waitlist_offer(db, replacement)
        return appointment
    if offer.status != "offer_sent":
        db.commit()
        raise HTTPException(status_code=409, detail=f"Offer is already {offer.status}")
    duration = offer.duration_minutes
    appointment_end = offer.slot_start + timedelta(minutes=duration)
    try:
        validate_slot(
            db,
            offer.clinic_id,
            offer.doctor_id,
            offer.slot_start,
            appointment_end,
            ignore_offer_id=offer.id,
        )
        validate_patient_slot(
            db,
            offer.clinic_id,
            offer.patient_id,
            offer.slot_start,
            offer.slot_start + timedelta(minutes=duration),
        )
    except HTTPException:
        offer.status = "expired"
        offer.resolved_at = datetime.utcnow()
        entry = db.get(WaitlistEntry, offer.waitlist_entry_id)
        if entry:
            entry.status = "waiting"
        audit(
            db,
            offer.clinic_id,
            offer.patient_id,
            "expired",
            offer.id,
            None,
            "Offered slot was no longer available",
        )
        replacement = _offer_next(
            db, offer.clinic_id, offer.doctor_id, offer.slot_start, offer.slot_end
        )
        db.commit()
        if replacement:
            notify_waitlist_offer(db, replacement)
        raise HTTPException(status_code=409, detail="Slot is no longer available")

    appointment = Appointment(
        clinic_id=offer.clinic_id,
        patient_id=offer.patient_id,
        doctor_id=offer.doctor_id,
        scheduled_start=offer.slot_start,
        scheduled_end=appointment_end,
        duration_minutes=duration,
        status="confirmed",
        reason=reason or "Waitlist conversion",
    )
    db.add(appointment)
    db.flush()
    offer.appointment_id = appointment.id
    offer.status = "accepted"
    offer.resolved_at = datetime.utcnow()
    entry = db.get(WaitlistEntry, offer.waitlist_entry_id)
    if entry:
        entry.status = "booked"
    audit(
        db,
        offer.clinic_id,
        offer.patient_id,
        "accepted",
        offer.id,
        user.id,
        "Patient accepted the offered slot and the appointment was booked",
        appointment.id,
    )
    db.commit()
    finalize_appointment(db, appointment)
    db.refresh(appointment)
    return appointment
