from datetime import date, datetime, time, timedelta
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import and_, select
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.core.permissions import require_roles
from app.database.connection import get_db
from app.integrations.email_service import send_email
from app.models.clinic import User
from app.models.clinic_management import (
    Appointment, Patient, Reminder, WaitlistOffer
)
from app.schemas.clinic_management import (
    AppointmentCancellation,
    AppointmentCreate,
    AppointmentReschedule,
    LateAppointmentRebook,
)
from app.services.appointment_service import (
    BOOKING_STATUSES,
    CLINIC_CLOSE_TIME,
    CLINIC_OPEN_TIME,
    DEFAULT_APPOINTMENT_DURATION_MINUTES,
    OCCUPYING_STATUSES,
    SLOT_INTERVAL_MINUTES,
    configured_clinic_breaks,
    ensure_doctor,
    ensure_patient,
    finalize_appointment,
    lock_doctor_schedule,
    lock_patient_schedule,
    validate_slot,
    validate_patient_slot,
)
from app.services.waitlist_service import (
    audit,
    expire_pending_offers,
    notify_waitlist_offer,
    offer_next,
)


router = APIRouter(prefix="/appointments", tags=["Appointments"])


def serialize(appointment: Appointment, db: Session) -> dict:
    patient = db.get(Patient, appointment.patient_id)
    patient_user = db.get(User, patient.user_id) if patient else None
    doctor = db.get(User, appointment.doctor_id)
    return {
        "id": appointment.id,
        "patient_id": appointment.patient_id,
        "patient_name": patient_user.full_name if patient_user else None,
        "doctor_id": appointment.doctor_id,
        "doctor_name": doctor.full_name if doctor else None,
        "scheduled_start": appointment.scheduled_start,
        "scheduled_end": appointment.scheduled_end,
        "duration_minutes": appointment.duration_minutes,
        "status": appointment.status,
        "reason": appointment.reason,
        "cancellation_reason": appointment.cancellation_reason,
        "rescheduled_from_id": appointment.rescheduled_from_id,
        "no_show_eligible_at": (
            appointment.scheduled_start
            + timedelta(minutes=get_settings().no_show_grace_period_minutes)
        ),
        "google_calendar_status": appointment.google_sync_status,
    }


def patient_profile(db: Session, user: User) -> Patient:
    patient = db.scalar(select(Patient).where(Patient.clinic_id == user.clinic_id, Patient.user_id == user.id))
    if not patient:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    return patient


@router.get("/availability")
def appointment_availability(
    doctor_id: int,
    appointment_date: date = Query(..., alias="date"),
    user: User = Depends(require_roles("doctor", "patient")),
    db: Session = Depends(get_db),
):
    new_offers = expire_pending_offers(db)
    db.commit()
    for offer in new_offers:
        notify_waitlist_offer(db, offer)
    ensure_doctor(db, user.clinic_id, doctor_id)
    day_start = datetime.combine(appointment_date, CLINIC_OPEN_TIME)
    day_end = datetime.combine(appointment_date, CLINIC_CLOSE_TIME)
    appointments = db.scalars(
        select(Appointment).where(
            and_(
                Appointment.clinic_id == user.clinic_id,
                Appointment.doctor_id == doctor_id,
                Appointment.status.in_(OCCUPYING_STATUSES),
                Appointment.scheduled_start < day_end,
                Appointment.scheduled_end > day_start,
            )
        )
    ).all()
    pending_offers = db.scalars(
        select(WaitlistOffer).where(
            WaitlistOffer.clinic_id == user.clinic_id,
            WaitlistOffer.doctor_id == doctor_id,
            WaitlistOffer.status == "offer_sent",
            WaitlistOffer.expires_at > datetime.utcnow(),
            WaitlistOffer.slot_start < day_end,
            WaitlistOffer.slot_end > day_start,
        )
    ).all()
    now = datetime.now()
    duration = DEFAULT_APPOINTMENT_DURATION_MINUTES
    last_start_offset = int((day_end - day_start).total_seconds() // 60) - duration
    slots = []
    for offset in range(0, last_start_offset + 1, SLOT_INTERVAL_MINUTES):
        slot_start = day_start + timedelta(minutes=offset)
        slot_end = slot_start + timedelta(minutes=duration)
        appointment_occupied = any(
            appointment.scheduled_start < slot_end
            and appointment.scheduled_end > slot_start
            for appointment in appointments
        )
        waitlist_offer = any(
            offer.slot_start < slot_end and offer.slot_end > slot_start
            for offer in pending_offers
        )
        occupied = appointment_occupied or waitlist_offer
        for break_start, break_end in configured_clinic_breaks():
            if slot_start.time() < break_end and slot_end.time() > break_start:
                occupied = True
                break
        slots.append({
            "start": slot_start.isoformat(),
            "available": slot_start >= now and not occupied,
            "waitlist_offer": waitlist_offer and not appointment_occupied,
        })
    return {
        "doctor_id": doctor_id,
        "date": appointment_date.isoformat(),
        "interval_minutes": SLOT_INTERVAL_MINUTES,
        "duration_minutes": duration,
        "slots": slots,
    }


@router.get("/queue")
def patient_queue(user: User = Depends(require_roles("patient")), db: Session = Depends(get_db)):
    patient = patient_profile(db, user)
    now = datetime.now()
    day_start = datetime.combine(now.date(), time.min)
    day_end = day_start + timedelta(days=1)
    day_appointments = db.scalars(
        select(Appointment).where(
            and_(
                Appointment.clinic_id == user.clinic_id,
                Appointment.scheduled_start >= day_start,
                Appointment.scheduled_start < day_end,
                Appointment.status.in_(BOOKING_STATUSES + ("completed",)),
            )
        ).order_by(Appointment.doctor_id, Appointment.scheduled_start, Appointment.id)
    ).all()
    patient_appointments = [
        item for item in day_appointments
        if item.patient_id == patient.id and item.status in BOOKING_STATUSES
    ]
    entries = []
    for appointment in patient_appointments:
        doctor_appointments = [
            item for item in day_appointments if item.doctor_id == appointment.doctor_id
        ]
        token_number = next(
            index for index, item in enumerate(doctor_appointments, start=1)
            if item.id == appointment.id
        )
        ahead = [
            item for item in doctor_appointments
            if item.status in BOOKING_STATUSES
            and item.scheduled_start < appointment.scheduled_start
            and item.scheduled_end > now
        ]
        cursor = now
        for earlier in ahead:
            cursor = max(cursor, earlier.scheduled_start, earlier.scheduled_end)
        cursor = max(cursor, appointment.scheduled_start)
        doctor = db.get(User, appointment.doctor_id)
        if now < appointment.scheduled_start:
            queue_status = "upcoming"
        elif now <= appointment.scheduled_end:
            queue_status = "in_progress"
        else:
            queue_status = "awaiting_clinic_update"
        entries.append({
            "appointment_id": appointment.id,
            "doctor_name": doctor.full_name if doctor else "Clinic doctor",
            "scheduled_start": appointment.scheduled_start.isoformat(),
            "token_number": token_number,
            "position": len(ahead) + 1,
            "patients_ahead": len(ahead),
            "estimated_wait_minutes": max(0, int((cursor - now).total_seconds() // 60)),
            "status": queue_status,
        })
    return {"checked_at": now.isoformat(), "entries": entries}


@router.get("/")
def list_appointments(
    scope: str = Query(default="all"),
    user: User = Depends(require_roles("doctor", "patient", "admin")),
    db: Session = Depends(get_db),
):
    query = select(Appointment).where(Appointment.clinic_id == user.clinic_id)
    if user.role == "patient":
        patient = patient_profile(db, user)
        query = query.where(Appointment.patient_id == patient.id)
    elif scope == "today":
        today = datetime.now().date()
        query = query.where(
            Appointment.scheduled_start >= datetime.combine(today, datetime.min.time()),
            Appointment.scheduled_start < datetime.combine(today, datetime.max.time()),
        )
    appointments = db.scalars(query.order_by(Appointment.scheduled_start.desc())).all()
    return [serialize(item, db) for item in appointments]


@router.post("/", status_code=201)
def create_appointment(payload: AppointmentCreate,
                       user: User = Depends(require_roles("doctor", "patient")),
                       db: Session = Depends(get_db)):
    if user.role == "patient":
        patient = patient_profile(db, user)
        payload_patient_id = patient.id
    else:
        payload_patient_id = payload.patient_id

    ensure_patient(db, user.clinic_id, payload_patient_id)
    ensure_doctor(db, user.clinic_id, payload.doctor_id)
    lock_doctor_schedule(db, user.clinic_id, payload.doctor_id)
    lock_patient_schedule(db, user.clinic_id, payload_patient_id)
    start = payload.scheduled_start.replace(tzinfo=None)
    end = start + timedelta(minutes=payload.duration_minutes)
    validate_slot(db, user.clinic_id, payload.doctor_id, start, end)
    validate_patient_slot(db, user.clinic_id, payload_patient_id, start, end)
    appointment = Appointment(
        clinic_id=user.clinic_id,
        patient_id=payload_patient_id,
        doctor_id=payload.doctor_id,
        scheduled_start=start,
        scheduled_end=end,
        duration_minutes=payload.duration_minutes,
        status="scheduled",
        reason=payload.reason,
        google_calendar_consent=payload.add_to_calendar,
    )
    db.add(appointment)
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=409, detail="This time slot was just reserved")
    finalization = finalize_appointment(db, appointment, email_sender=send_email)
    response = serialize(appointment, db)
    response.update(finalization)
    return response


@router.patch("/{appointment_id}/reschedule")
def reschedule_appointment(appointment_id: int, payload: AppointmentReschedule,
                           user: User = Depends(require_roles("doctor", "patient", "admin")),
                           db: Session = Depends(get_db)):
    appointment = db.get(Appointment, appointment_id)
    if not appointment or appointment.clinic_id != user.clinic_id:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if user.role == "patient":
        patient = patient_profile(db, user)
        if appointment.patient_id != patient.id:
            raise HTTPException(status_code=403, detail="Not authorized for this appointment")
    if appointment.status not in BOOKING_STATUSES:
        raise HTTPException(status_code=409, detail="Only booked appointments can be rescheduled")
    lock_doctor_schedule(db, appointment.clinic_id, appointment.doctor_id)
    lock_patient_schedule(db, appointment.clinic_id, appointment.patient_id)
    db.refresh(appointment)
    if appointment.status not in BOOKING_STATUSES:
        raise HTTPException(status_code=409, detail="Appointment can no longer be rescheduled")
    start = payload.scheduled_start.replace(tzinfo=None)
    end = start + timedelta(minutes=payload.duration_minutes)
    validate_slot(db, user.clinic_id, appointment.doctor_id, start, end, appointment.id)
    validate_patient_slot(
        db, user.clinic_id, appointment.patient_id, start, end, appointment.id
    )
    previous_id = appointment.id
    google_event_id = appointment.google_event_id
    appointment.status = "rescheduled"
    appointment.google_event_id = None
    appointment.google_sync_status = "synced"
    reminders = db.scalars(
        select(Reminder).where(
            Reminder.appointment_id == appointment.id,
            Reminder.status.in_(["scheduled", "retrying", "queued"]),
        )
    ).all()
    for reminder in reminders:
        reminder.status = "cancelled"
    replacement = Appointment(
        clinic_id=appointment.clinic_id,
        patient_id=appointment.patient_id,
        doctor_id=appointment.doctor_id,
        scheduled_start=start,
        scheduled_end=end,
        duration_minutes=payload.duration_minutes,
        status="scheduled",
        reason=appointment.reason,
        rescheduled_from_id=previous_id,
        google_event_id=google_event_id,
    )
    db.add(replacement)
    db.flush()
    audit(
        db,
        appointment.clinic_id,
        appointment.patient_id,
        "appointment_rescheduled",
        None,
        user.id,
        f"Appointment rescheduled into appointment {replacement.id}",
        appointment.id,
    )
    db.commit()
    finalization = finalize_appointment(db, replacement, email_sender=send_email)
    response = serialize(replacement, db)
    response["previous_appointment_id"] = previous_id
    response.update(finalization)
    return response


@router.post("/{appointment_id}/cancel")
def cancel_appointment(appointment_id: int,
                       payload: AppointmentCancellation | None = Body(default=None),
                       user: User = Depends(require_roles("doctor", "patient", "admin")),
                       db: Session = Depends(get_db)):
    appointment = db.get(Appointment, appointment_id)
    if not appointment or appointment.clinic_id != user.clinic_id:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if user.role == "patient":
        patient = patient_profile(db, user)
        if appointment.patient_id != patient.id:
            raise HTTPException(status_code=403, detail="Not authorized for this appointment")
    if appointment.status not in BOOKING_STATUSES:
        raise HTTPException(status_code=409, detail="Appointment cannot be cancelled")
    lock_doctor_schedule(db, appointment.clinic_id, appointment.doctor_id)
    db.refresh(appointment)
    if appointment.status not in BOOKING_STATUSES:
        raise HTTPException(status_code=409, detail="Appointment cannot be cancelled")
    appointment.status = "cancelled"
    appointment.cancellation_reason = (
        payload.reason.strip()
        if payload and payload.reason and payload.reason.strip()
        else "Reason not provided"
    )
    appointment.cancelled_by_user_id = user.id
    reminders = db.scalars(
        select(Reminder).where(
            Reminder.appointment_id == appointment.id,
            Reminder.status.in_(["scheduled", "retrying", "queued"]),
        )
    ).all()
    for reminder in reminders:
        reminder.status = "cancelled"
    audit(
        db,
        appointment.clinic_id,
        appointment.patient_id,
        "appointment_cancelled",
        None,
        user.id,
        f"Cancellation reason: {appointment.cancellation_reason}",
        appointment.id,
    )
    replacement_offer = None
    if appointment.scheduled_start > datetime.now():
        replacement_offer = offer_next(
            db,
            appointment.clinic_id,
            appointment.doctor_id,
            appointment.scheduled_start,
            appointment.scheduled_end,
        )
    db.commit()
    db.refresh(appointment)
    from app.services.google_calendar_service import queue_appointment_calendar_sync
    google_calendar_status = queue_appointment_calendar_sync(db, appointment)
    response = serialize(appointment, db)
    response["google_calendar_status"] = google_calendar_status
    if replacement_offer:
        response["waitlist_offer_notification"] = notify_waitlist_offer(db, replacement_offer)
    return response


@router.post("/{appointment_id}/no-show")
def confirm_no_show(
    appointment_id: int,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    appointment = db.get(Appointment, appointment_id)
    if not appointment or appointment.clinic_id != user.clinic_id:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if appointment.status not in BOOKING_STATUSES:
        raise HTTPException(status_code=409, detail="Only booked appointments can be marked no-show")
    eligible_at = appointment.scheduled_start + timedelta(
        minutes=get_settings().no_show_grace_period_minutes
    )
    if datetime.now() < eligible_at:
        raise HTTPException(
            status_code=409,
            detail=f"No-show confirmation is available after {eligible_at.isoformat()}",
        )
    lock_doctor_schedule(db, appointment.clinic_id, appointment.doctor_id)
    db.refresh(appointment)
    if appointment.status not in BOOKING_STATUSES:
        raise HTTPException(status_code=409, detail="Only booked appointments can be marked no-show")
    appointment.status = "no_show"
    appointment.no_show_confirmed_by_id = user.id
    appointment.no_show_confirmed_at = datetime.utcnow()
    reminders = db.scalars(
        select(Reminder).where(
            Reminder.appointment_id == appointment.id,
            Reminder.status.in_(["scheduled", "retrying", "queued"]),
        )
    ).all()
    for reminder in reminders:
        reminder.status = "cancelled"
    audit(
        db,
        appointment.clinic_id,
        appointment.patient_id,
        "no_show_confirmed",
        None,
        user.id,
        "Administrator confirmed the patient did not attend after the grace period",
        appointment.id,
    )
    db.commit()
    db.refresh(appointment)
    return serialize(appointment, db)


@router.post("/{appointment_id}/late-rebook", status_code=201)
def late_rebook_appointment(
    appointment_id: int,
    payload: LateAppointmentRebook,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    original = db.get(Appointment, appointment_id)
    if not original or original.clinic_id != user.clinic_id:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if original.status != "no_show":
        raise HTTPException(status_code=409, detail="Only no-show appointments can be rebooked here")
    if not payload.patient_confirmed:
        raise HTTPException(status_code=400, detail="Patient confirmation is required")
    lock_doctor_schedule(db, original.clinic_id, original.doctor_id)
    lock_patient_schedule(db, original.clinic_id, original.patient_id)
    db.refresh(original)
    if original.status != "no_show":
        raise HTTPException(status_code=409, detail="Only no-show appointments can be rebooked here")
    if db.scalar(
        select(Appointment).where(Appointment.rescheduled_from_id == original.id)
    ):
        raise HTTPException(status_code=409, detail="This no-show appointment has already been rebooked")
    start = payload.scheduled_start.replace(tzinfo=None)
    end = start + timedelta(minutes=original.duration_minutes)
    validate_slot(db, original.clinic_id, original.doctor_id, start, end)
    validate_patient_slot(db, original.clinic_id, original.patient_id, start, end)
    replacement = Appointment(
        clinic_id=original.clinic_id,
        patient_id=original.patient_id,
        doctor_id=original.doctor_id,
        scheduled_start=start,
        scheduled_end=end,
        duration_minutes=original.duration_minutes,
        status="confirmed",
        reason=payload.reason or original.reason or "Late arrival rebooking",
        rescheduled_from_id=original.id,
    )
    db.add(replacement)
    db.flush()
    audit(
        db,
        original.clinic_id,
        original.patient_id,
        "late_rebooking_created",
        None,
        user.id,
        f"Patient confirmed; created appointment {replacement.id}",
        original.id,
    )
    db.commit()
    finalization = finalize_appointment(db, replacement, email_sender=send_email)
    response = serialize(replacement, db)
    response["original_appointment_id"] = original.id
    response.update(finalization)
    return response


@router.post("/{appointment_id}/status")
def update_status(appointment_id: int, status_value: str = Query(..., alias="status"),
                  user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    appointment = db.get(Appointment, appointment_id)
    if not appointment or appointment.clinic_id != user.clinic_id:
        raise HTTPException(status_code=404, detail="Appointment not found")
    transitions = {
        "scheduled": {"confirmed", "checked_in", "in_progress", "completed"},
        "confirmed": {"checked_in", "in_progress", "completed"},
        "checked_in": {"in_progress", "completed"},
        "in_progress": {"completed"},
    }
    if status_value not in transitions:
        raise HTTPException(status_code=400, detail="Invalid appointment status")
    if status_value == appointment.status:
        return serialize(appointment, db)
    if status_value not in transitions.get(appointment.status, set()):
        raise HTTPException(
            status_code=409,
            detail=f"Appointment cannot transition from {appointment.status} to {status_value}",
        )
    previous_status = appointment.status
    appointment.status = status_value
    audit(
        db,
        appointment.clinic_id,
        appointment.patient_id,
        "appointment_status_changed",
        None,
        user.id,
        f"Appointment status changed from {previous_status} to {status_value}",
        appointment.id,
    )
    db.commit()
    db.refresh(appointment)
    return serialize(appointment, db)
