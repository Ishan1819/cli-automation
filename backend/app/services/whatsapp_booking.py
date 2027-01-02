import hashlib
import json
import re
import secrets
from datetime import date, datetime, time, timedelta, timezone
from urllib.parse import urlencode

from fastapi import HTTPException
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.v1.scheduling import list_active_doctors
from app.core.phone import normalize_phone
from app.core.token_store import get_redis_client
from app.models.profiles import DoctorProfile, PatientProfile
from app.models.appointment_notifications import AppointmentNotification
from app.models.scheduling import Appointment
from app.models.user import User
from app.schemas.appointments import AppointmentCreate
from app.services.appointment_booking import create_patient_appointment
from app.services.appointment_notifications import schedule_appointment_notifications
from app.services.appointment_slots import available_slot_times, lock_doctor_schedule
from app.services.patient_otp import find_active_patient, issue_patient_otp, verify_patient_otp
from app.services.whatsapp_service import public_frontend_url, send_whatsapp_message


STATE_TTL_SECONDS = 30 * 60
DELIVERY_TTL_SECONDS = 2 * 24 * 60 * 60
PROCESSING_TTL_SECONDS = 60
LOCK_TTL_SECONDS = 30
RESCHEDULE_BLOCKED_STATUSES = {
    "cancelled",
    "canceled",
    "completed",
    "in_consultation",
    "checked_in",
    "no_show",
}
_RELEASE_LOCK_SCRIPT = (
    "if redis.call('get', KEYS[1]) == ARGV[1] "
    "then return redis.call('del', KEYS[1]) else return 0 end"
)


class WhatsAppConversationUnavailable(RuntimeError):
    pass


def handle_incoming_whatsapp(
    message_sid: str,
    sender: str,
    message: str,
    db: Session,
) -> str | None:
    phone = _normalize_phone(sender)
    if not phone:
        return "I couldn't read this WhatsApp number. Please contact the Clinova clinic."

    try:
        client = get_redis_client()
        delivery_key = _delivery_key(message_sid)
        if not client.set(
            delivery_key,
            "processing",
            ex=PROCESSING_TTL_SECONDS,
            nx=True,
        ):
            cached_reply = client.get(delivery_key)
            if isinstance(cached_reply, str) and cached_reply.startswith("done:"):
                try:
                    reply = json.loads(cached_reply[len("done:") :])
                except json.JSONDecodeError:
                    return None
                return reply if isinstance(reply, str) else None
            return None

        conversation_key = _conversation_key(phone)
        lock_token = secrets.token_urlsafe(18)
        lock_key = f"{conversation_key}:lock"
        if not client.set(lock_key, lock_token, ex=LOCK_TTL_SECONDS, nx=True):
            reply = "I'm still processing your previous message. Please send your reply again in a moment."
            client.set(
                delivery_key,
                f"done:{json.dumps(reply)}",
                ex=DELIVERY_TTL_SECONDS,
            )
            return reply

        try:
            reply = _continue_conversation(client, conversation_key, phone, message, db)
            client.set(
                delivery_key,
                f"done:{json.dumps(reply)}",
                ex=DELIVERY_TTL_SECONDS,
            )
            return reply
        finally:
            client.eval(_RELEASE_LOCK_SCRIPT, 1, lock_key, lock_token)
    except RedisError as exc:
        raise WhatsAppConversationUnavailable(
            "WhatsApp conversation storage is unavailable"
        ) from exc


def _continue_conversation(
    client: Redis,
    conversation_key: str,
    phone: str,
    message: str,
    db: Session,
) -> str:
    state = _load_state(client, conversation_key)
    if state and state.get("stage") not in {
        "awaiting_channel",
        "awaiting_otp",
        "awaiting_doctor",
        "collecting",
        "collecting_patient_details",
        "awaiting_confirmation",
        "booked",
        "selecting_reschedule_appointment",
        "collecting_reschedule_datetime",
        "awaiting_reschedule_confirmation",
    }:
        _clear_state(client, conversation_key)
        state = {}
    if state.get("stage") == "booked" and not isinstance(state.get("appointment_id"), int):
        _clear_state(client, conversation_key)
        state = {}
    text = message.strip()
    if not text:
        return "Send a message to get started.\n\nExamples:\n• Hi\n• I want to book an appointment"

    normalized_text = text.casefold()
    if state.get("stage") == "collecting_patient_details":
        if _is_cancellation(text):
            _clear_state(client, conversation_key)
            return "Patient registration cancelled. Send a new message whenever you're ready."
        return _continue_patient_registration(
            client,
            conversation_key,
            phone,
            state,
            text,
            db,
        )
    if _is_reschedule_request(text):
        return _start_reschedule(client, conversation_key, phone, db)

    if not state:
        if _is_greeting(text):
            return _welcome_message()
        if _is_booking_request(text):
            _save_state(
                client,
                conversation_key,
                {
                    "stage": "awaiting_channel",
                    **_date_time_state(text),
                },
            )
            return _booking_options()
        return _welcome_message()

    if state.get("stage") == "awaiting_channel":
        if _is_reschedule_option(text):
            return _start_reschedule(client, conversation_key, phone, db)
        if _is_website_option(text):
            _clear_state(client, conversation_key)
            return _website_booking_instructions()
        if _is_whatsapp_option(text):
            user = find_active_patient(db, phone)
            patient = (
                db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
                if user
                else None
            )
            if not user or not patient:
                return _start_patient_registration(client, conversation_key, state)
            code = issue_patient_otp(db, phone)
            if not code:
                raise HTTPException(status_code=503, detail="Unable to create a patient OTP")
            send_whatsapp_message(
                f"whatsapp:{phone}",
                _otp_delivery_message(code),
            )
            _save_state(
                client,
                conversation_key,
                {
                    "stage": "awaiting_otp",
                    "patient_user_id": user.id,
                    **_date_time_state_from_state(state),
                },
            )
            return (
                "I sent a 6-digit OTP to this WhatsApp number.\n\n"
                "• Enter the code here to verify and continue.\n"
                "• It expires in 5 minutes."
            )
        return _booking_options()

    if state.get("stage") == "awaiting_otp":
        user = find_active_patient(db, phone)
        if not user or user.id != state.get("patient_user_id"):
            return _start_patient_registration(client, conversation_key, state)
        if normalized_text in {"resend", "send again"}:
            code = issue_patient_otp(db, phone)
            if not code:
                raise HTTPException(status_code=503, detail="Unable to create a patient OTP")
            send_whatsapp_message(
                f"whatsapp:{phone}",
                _otp_delivery_message(code),
            )
            return (
                "I sent a new 6-digit OTP.\n\n"
                "• Enter it here to continue.\n"
                "• It expires in 5 minutes."
            )
        try:
            user = verify_patient_otp(db, phone, text)
        except HTTPException as exc:
            if exc.status_code != 401:
                raise
            return (
                "That code is invalid or expired.\n"
                "• Reply RESEND to get a new code."
            )

        patient = db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
        if not patient:
            return _start_patient_registration(client, conversation_key, state)
        if state.get("intent") == "reschedule":
            return _show_reschedule_appointments(
                client,
                conversation_key,
                user,
                patient,
                db,
            )
        doctors = list_active_doctors(db)
        if not doctors:
            _clear_state(client, conversation_key)
            return (
                "Your phone is verified, but no doctors are available right now.\n"
                f"• Check the Clinova website: {_website_url()}"
            )
        _save_state(
            client,
            conversation_key,
            {
                "stage": "awaiting_doctor",
                "verified_user_id": user.id,
                "doctor_options": [
                    {"id": doctor["id"], "name": doctor["full_name"]}
                    for doctor in doctors
                ],
                **_date_time_state_from_state(state),
            },
        )
        return "Your phone is verified.\n" + _doctor_question(doctors)

    user = None
    patient = None
    if state.get("verified_user_id"):
        user = find_active_patient(db, phone)
        if not user or user.id != state.get("verified_user_id"):
            _clear_state(client, conversation_key)
            return _booking_options()
        patient = db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
        if not patient:
            return _start_patient_registration(client, conversation_key, state)

    if state.get("stage") in {
        "selecting_reschedule_appointment",
        "collecting_reschedule_datetime",
        "awaiting_reschedule_confirmation",
    }:
        if not user or not patient:
            _clear_state(client, conversation_key)
            return "Your patient account could not be verified. Please start again."
        return _continue_reschedule(
            client,
            conversation_key,
            state,
            text,
            user,
            patient,
            db,
        )

    if state.get("stage") == "awaiting_confirmation":
        if _is_confirmation(text):
            if not user or not patient:
                _clear_state(client, conversation_key)
                return _booking_options()
            return _confirm_appointment(client, conversation_key, state, user, patient, db)
        if _is_cancellation(text):
            _clear_state(client, conversation_key)
            return (
                "Booking request cancelled.\n"
                "Send “book appointment” whenever you’re ready to start again."
            )
        confirmation_date = _state_date(state)
        confirmation_time = _state_time(state)
        date_text = (
            confirmation_date.strftime("%A, %B %d, %Y")
            if confirmation_date
            else "not set"
        )
        time_text = (
            confirmation_time.strftime("%I:%M %p")
            if confirmation_time
            else "not set"
        )
        return (
            "Please confirm your appointment:\n\n"
            f"• Doctor: {state.get('doctor_name', 'your selected doctor')}\n"
            f"• Date: {date_text}\n"
            f"• Time: {time_text}\n\n"
            "Reply YES to confirm or NO to cancel."
        )

    if state.get("stage") == "booked":
        if not _is_booking_request(text):
            return (
                "This appointment is already booked.\n"
                f"• Appointment ID: {state['appointment_id']}\n\n"
                "Send “book appointment” to start another booking."
            )
        state = {"verified_user_id": user.id if user else None}
        _save_state(client, conversation_key, state)

    requested_date = _parse_date(text) or _state_date(state)
    requested_time = _parse_time(text) or _state_time(state)
    doctors = list_active_doctors(db)
    selected_doctor = _selected_doctor(text, state, doctors)

    if selected_doctor is None:
        if not doctors:
            _clear_state(client, conversation_key)
            return (
                "No doctors are available right now.\n"
                f"• Check the Clinova website: {_website_url()}"
            )
        _save_state(
            client,
            conversation_key,
            {
                "stage": "awaiting_doctor",
                "verified_user_id": user.id if user else None,
                "doctor_options": [
                    {"id": doctor["id"], "name": doctor["full_name"]}
                    for doctor in doctors
                ],
                "appointment_date": requested_date.isoformat() if requested_date else None,
                "start_time": requested_time.strftime("%H:%M") if requested_time else None,
            },
        )
        return _doctor_question(doctors)

    doctor_id = selected_doctor["id"]
    doctor_name = selected_doctor["full_name"]
    if not requested_date:
        _save_state(
            client,
            conversation_key,
            {
                "stage": "collecting",
                "verified_user_id": user.id if user else None,
                "doctor_id": doctor_id,
                "doctor_name": doctor_name,
            },
        )
        return (
            "What date would you like?\n"
            f"• Enter the date as YYYY-MM-DD (for example: {(date.today() + timedelta(days=1)).isoformat()})\n"
            "• Or reply: tomorrow"
        )

    if requested_date < date.today():
        _save_state(
            client,
            conversation_key,
            {
                "stage": "collecting",
                "verified_user_id": user.id if user else None,
                "doctor_id": doctor_id,
                "doctor_name": doctor_name,
            },
        )
        return "That date has passed. Please send a future date."

    if not requested_time:
        _save_state(
            client,
            conversation_key,
            {
                "stage": "collecting",
                "verified_user_id": user.id if user else None,
                "doctor_id": doctor_id,
                "doctor_name": doctor_name,
                "appointment_date": requested_date.isoformat(),
            },
        )
        return (
            "What time would you like?\n"
            "• Include AM/PM, for example: 6 PM"
        )

    try:
        available = requested_time in available_slot_times(db, doctor_id, requested_date)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        _clear_state(client, conversation_key)
        return (
            "That doctor is no longer available.\n"
            "Please start again to choose another doctor."
        )
    if requested_date == date.today() and requested_time <= datetime.now().time():
        available = False

    if not available:
        _save_state(
            client,
            conversation_key,
            {
                "stage": "collecting",
                "verified_user_id": user.id if user else None,
                "doctor_id": doctor_id,
                "doctor_name": doctor_name,
                "appointment_date": requested_date.isoformat(),
            },
        )
        slots_url = _website_url(
            doctor_id=doctor_id,
            appointment_date=requested_date,
        )
        return (
            f"That time is unavailable for {doctor_name} on {requested_date:%B %d, %Y}.\n\n"
            f"• Check live availability: {slots_url}\n"
            "• Or reply here with another time."
        )

    state = {
        "stage": "awaiting_confirmation",
        "verified_user_id": user.id if user else None,
        "doctor_id": doctor_id,
        "doctor_name": doctor_name,
        "appointment_date": requested_date.isoformat(),
        "start_time": requested_time.strftime("%H:%M"),
    }
    _save_state(client, conversation_key, state)
    return (
        "Please confirm your appointment:\n\n"
        f"• Doctor: {doctor_name}\n"
        f"• Date: {requested_date:%A, %B %d, %Y}\n"
        f"• Time: {requested_time:%I:%M %p}\n\n"
        "Reply YES to book or NO to cancel."
    )


def _confirm_appointment(
    client: Redis,
    conversation_key: str,
    state: dict,
    user: User,
    patient: PatientProfile,
    db: Session,
) -> str:
    requested_date = _state_date(state)
    requested_time = _state_time(state)
    if requested_date is None or requested_time is None:
        _clear_state(client, conversation_key)
        return "This booking request expired. Send “book appointment” to start again."

    try:
        doctor_id = int(state["doctor_id"])
    except (KeyError, TypeError, ValueError):
        _clear_state(client, conversation_key)
        return "This booking request expired. Send “book appointment” to start again."
    if doctor_id <= 0:
        _clear_state(client, conversation_key)
        return "This booking request expired. Send “book appointment” to start again."
    existing = db.scalar(
        select(Appointment).where(
            Appointment.patient_id == patient.id,
            Appointment.doctor_id == doctor_id,
            Appointment.appointment_date == requested_date,
            Appointment.start_time == requested_time,
            Appointment.cancelled_at.is_(None),
            func.lower(Appointment.status).notin_({"cancelled", "canceled"}),
        )
    )
    if existing:
        appointment = existing
    else:
        try:
            appointment = create_patient_appointment(
                db,
                user,
                patient,
                AppointmentCreate(
                    doctor_id=doctor_id,
                    appointment_date=requested_date,
                    start_time=requested_time,
                ),
                confirmation_already_delivered=True,
            )
        except HTTPException as exc:
            if exc.status_code not in {400, 404, 409}:
                raise
            _save_state(
                client,
                conversation_key,
                {
                    "stage": "collecting",
                    "doctor_id": doctor_id,
                    "doctor_name": state["doctor_name"],
                    "appointment_date": requested_date.isoformat(),
                },
            )
            slots_url = _website_url(
                doctor_id=doctor_id,
                appointment_date=requested_date,
            )
            return (
                "That time was just booked, so I couldn't confirm it.\n\n"
                f"• Check the latest availability: {slots_url}\n"
                "• Or reply here with another time."
            )

    doctor = db.get(DoctorProfile, appointment.doctor_id)
    doctor_user = db.get(User, doctor.user_id) if doctor else None
    if not doctor_user:
        raise HTTPException(status_code=503, detail="Unable to prepare appointment confirmation")

    client.set(
        conversation_key,
        json.dumps(
            {
                "stage": "booked",
                "appointment_id": appointment.id,
            }
        ),
        ex=STATE_TTL_SECONDS,
    )
    return (
        "Your appointment is confirmed.\n\n"
        f"• Appointment ID: {appointment.id}\n"
        f"• Doctor: {doctor_user.full_name}\n"
        f"• Date: {appointment.appointment_date:%A, %B %d, %Y}\n"
        f"• Time: {appointment.start_time:%I:%M %p}"
    )


def _start_reschedule(
    client: Redis,
    conversation_key: str,
    phone: str,
    db: Session,
) -> str:
    user = find_active_patient(db, phone)
    patient = (
        db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
        if user
        else None
    )
    if not user or not patient:
        _clear_state(client, conversation_key)
        return (
            "I couldn't find a patient account for this WhatsApp number. "
            f"Please sign in on the Clinova website: {_website_url()}"
        )

    code = issue_patient_otp(db, phone)
    if not code:
        raise HTTPException(status_code=503, detail="Unable to create a patient OTP")
    send_whatsapp_message(f"whatsapp:{phone}", _otp_delivery_message(code))
    _save_state(
        client,
        conversation_key,
        {
            "stage": "awaiting_otp",
            "intent": "reschedule",
            "patient_user_id": user.id,
        },
    )
    return (
        "To protect your account, I sent a 6-digit OTP to this WhatsApp number.\n\n"
        "• Enter the code here to view your upcoming appointments.\n"
        "• It expires in 5 minutes."
    )


def _show_reschedule_appointments(
    client: Redis,
    conversation_key: str,
    user: User,
    patient: PatientProfile,
    db: Session,
) -> str:
    rows = db.execute(
        select(Appointment, User.full_name)
        .join(DoctorProfile, DoctorProfile.id == Appointment.doctor_id)
        .join(User, User.id == DoctorProfile.user_id)
        .where(
            Appointment.patient_id == patient.id,
            Appointment.appointment_date >= date.today(),
            Appointment.cancelled_at.is_(None),
            func.lower(Appointment.status).notin_(RESCHEDULE_BLOCKED_STATUSES),
        )
        .order_by(Appointment.appointment_date, Appointment.start_time, Appointment.id)
    ).all()
    now = datetime.now()
    upcoming = [
        (appointment, doctor_name)
        for appointment, doctor_name in rows
        if datetime.combine(appointment.appointment_date, appointment.start_time) > now
    ]
    if not upcoming:
        _clear_state(client, conversation_key)
        return "You don't have any upcoming appointments to reschedule."

    options = [
        {
            "id": appointment.id,
            "label": (
                f"{appointment.appointment_date:%a, %b %d, %Y} at "
                f"{appointment.start_time:%I:%M %p} with Dr. {doctor_name}"
            ),
        }
        for appointment, doctor_name in upcoming
    ]
    _save_state(
        client,
        conversation_key,
        {
            "stage": "selecting_reschedule_appointment",
            "verified_user_id": user.id,
            "appointment_options": options,
        },
    )
    return _reschedule_appointment_question(options)


def _continue_reschedule(
    client: Redis,
    conversation_key: str,
    state: dict,
    text: str,
    user: User,
    patient: PatientProfile,
    db: Session,
) -> str:
    stage = state.get("stage")
    if stage == "selecting_reschedule_appointment":
        if _is_cancellation(text):
            _clear_state(client, conversation_key)
            return "Rescheduling cancelled. Your existing appointments are unchanged."
        options = state.get("appointment_options", [])
        if not text.strip().isdigit():
            return _reschedule_appointment_question(options)
        option_index = int(text.strip()) - 1
        if not 0 <= option_index < len(options):
            return _reschedule_appointment_question(options)
        appointment_id = options[option_index].get("id")
        appointment = db.scalar(
            select(Appointment).where(
                Appointment.id == appointment_id,
                Appointment.patient_id == patient.id,
                Appointment.cancelled_at.is_(None),
                func.lower(Appointment.status).notin_(RESCHEDULE_BLOCKED_STATUSES),
            )
        )
        if not appointment or datetime.combine(
            appointment.appointment_date, appointment.start_time
        ) <= datetime.now():
            return _show_reschedule_appointments(
                client,
                conversation_key,
                user,
                patient,
                db,
            )
        if datetime.combine(appointment.appointment_date, appointment.start_time) <= (
            datetime.now() + timedelta(hours=1)
        ):
            return (
                "This appointment is within 1 hour and can no longer be rescheduled.\n\n"
                + _reschedule_appointment_question(state.get("appointment_options", []))
            )
        doctor = db.get(DoctorProfile, appointment.doctor_id)
        doctor_user = db.get(User, doctor.user_id) if doctor else None
        doctor_name = doctor_user.full_name if doctor_user else "your doctor"
        _save_state(
            client,
            conversation_key,
            {
                "stage": "collecting_reschedule_datetime",
                "verified_user_id": user.id,
                "appointment_id": appointment.id,
                "doctor_name": doctor_name,
            },
        )
        return (
            f"What new date and time would you like for your appointment with Dr. {doctor_name}?\n"
            "• Send both together, for example: 2027-01-05 at 9:30 AM\n"
            "• You can also reply CANCEL to keep the current appointment."
        )

    appointment_id = state.get("appointment_id")
    appointment = db.scalar(
        select(Appointment).where(
            Appointment.id == appointment_id,
            Appointment.patient_id == patient.id,
            Appointment.cancelled_at.is_(None),
            func.lower(Appointment.status).notin_(RESCHEDULE_BLOCKED_STATUSES),
        )
    )
    if not appointment:
        _clear_state(client, conversation_key)
        return "That appointment is no longer available to reschedule. Please start again."

    if stage == "collecting_reschedule_datetime":
        if _is_cancellation(text):
            _clear_state(client, conversation_key)
            return "Rescheduling cancelled. Your existing appointment is unchanged."
        requested_date = _parse_date(text) or _state_date(state)
        requested_time = _parse_time(text) or _state_time(state)
        if not requested_date or not requested_time:
            _save_state(
                client,
                conversation_key,
                {
                    **state,
                    "appointment_date": requested_date.isoformat() if requested_date else None,
                    "start_time": requested_time.strftime("%H:%M") if requested_time else None,
                },
            )
            if not requested_date:
                return "Please send the new date as YYYY-MM-DD or say tomorrow."
            return "Please include the new time, for example: 9:30 AM."
        if datetime.combine(requested_date, requested_time) <= datetime.now():
            return "The new date and time must be in the future. Please send another date and time."
        if (
            requested_date == appointment.appointment_date
            and requested_time == appointment.start_time
        ):
            return "That is the current appointment time. Please choose a different date or time."
        try:
            available = requested_time in available_slot_times(
                db,
                appointment.doctor_id,
                requested_date,
            )
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            available = False
        if not available:
            slots_url = _website_url(
                doctor_id=appointment.doctor_id,
                appointment_date=requested_date,
            )
            return (
                "That time is unavailable for your doctor.\n"
                f"• Check live availability: {slots_url}\n"
                "• Reply with another date and time."
            )

        _save_state(
            client,
            conversation_key,
            {
                **state,
                "stage": "awaiting_reschedule_confirmation",
                "appointment_date": requested_date.isoformat(),
                "start_time": requested_time.strftime("%H:%M"),
            },
        )
        return (
            "Please confirm the rescheduled appointment:\n\n"
            f"• Doctor: {state.get('doctor_name', 'your doctor')}\n"
            f"• New date: {requested_date:%A, %B %d, %Y}\n"
            f"• New time: {requested_time:%I:%M %p}\n\n"
            "Reply YES to confirm or NO to keep the existing appointment."
        )

    if stage == "awaiting_reschedule_confirmation":
        if _is_cancellation(text):
            _clear_state(client, conversation_key)
            return "Rescheduling cancelled. Your existing appointment is unchanged."
        if not _is_confirmation(text):
            requested_date = _state_date(state)
            requested_time = _state_time(state)
            return (
                "Please confirm the rescheduled appointment:\n\n"
                f"• Doctor: {state.get('doctor_name', 'your doctor')}\n"
                f"• New date: {requested_date:%A, %B %d, %Y}\n"
                f"• New time: {requested_time:%I:%M %p}\n\n"
                "Reply YES to confirm or NO to keep the existing appointment."
            )

        return _confirm_reschedule(
            client,
            conversation_key,
            state,
            appointment,
            user,
            db,
        )

    _clear_state(client, conversation_key)
    return "This rescheduling request expired. Send “reschedule appointment” to start again."


def _confirm_reschedule(
    client: Redis,
    conversation_key: str,
    state: dict,
    appointment: Appointment,
    user: User,
    db: Session,
) -> str:
    requested_date = _state_date(state)
    requested_time = _state_time(state)
    if requested_date is None or requested_time is None:
        _clear_state(client, conversation_key)
        return "This rescheduling request expired. Please start again."

    lock_doctor_schedule(db, appointment.doctor_id)
    db.refresh(appointment)
    if (
        appointment.cancelled_at is not None
        or appointment.status.casefold() in RESCHEDULE_BLOCKED_STATUSES
    ):
        _clear_state(client, conversation_key)
        return "That appointment can no longer be rescheduled. Please start again."
    if datetime.combine(appointment.appointment_date, appointment.start_time) <= (
        datetime.now() + timedelta(hours=1)
    ):
        _clear_state(client, conversation_key)
        return "This appointment is now within 1 hour, so it can no longer be rescheduled."
    if datetime.combine(requested_date, requested_time) <= datetime.now():
        return "The new date and time must be in the future. Please send another date and time."
    try:
        available = requested_time in available_slot_times(
            db,
            appointment.doctor_id,
            requested_date,
        )
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        available = False
    if not available:
        _save_state(
            client,
            conversation_key,
            {
                **state,
                "stage": "collecting_reschedule_datetime",
                "appointment_date": None,
                "start_time": None,
            },
        )
        return "That time was just booked. Please send another date and time."

    replacement = Appointment(
        patient_id=appointment.patient_id,
        doctor_id=appointment.doctor_id,
        appointment_date=requested_date,
        start_time=requested_time,
        status="confirmed",
        reason=appointment.reason,
        created_at=datetime.now(),
    )
    db.add(replacement)
    db.flush()
    db.execute(
        delete(AppointmentNotification).where(
            AppointmentNotification.appointment_id == appointment.id
        )
    )
    db.delete(appointment)
    schedule_appointment_notifications(db, replacement, include_confirmation=False)
    db.commit()
    db.refresh(replacement)
    _save_state(
        client,
        conversation_key,
        {"stage": "rescheduled", "appointment_id": replacement.id},
    )
    doctor = db.get(DoctorProfile, replacement.doctor_id)
    doctor_user = db.get(User, doctor.user_id) if doctor else None
    return (
        "Your appointment has been rescheduled and confirmed.\n\n"
        f"• New appointment ID: {replacement.id}\n"
        f"• Doctor: {doctor_user.full_name if doctor_user else state.get('doctor_name', 'your doctor')}\n"
        f"• Date: {replacement.appointment_date:%A, %B %d, %Y}\n"
        f"• Time: {replacement.start_time:%I:%M %p}\n"
        "Your previous appointment has been removed."
    )


def _normalize_phone(value: str) -> str | None:
    return normalize_phone(value)


def _load_state(client, key: str) -> dict:
    value = client.get(key)
    if not value:
        return {}
    try:
        state = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        client.delete(key)
        return {}
    return state if isinstance(state, dict) else {}


def _save_state(client, key: str, state: dict) -> None:
    client.set(key, json.dumps(state), ex=STATE_TTL_SECONDS)


def _clear_state(client, key: str) -> None:
    client.delete(key)


def _start_patient_registration(client, conversation_key: str, state: dict) -> str:
    _save_state(
        client,
        conversation_key,
        {
            "stage": "collecting_patient_details",
            "patient_signup_step": "details",
            "patient_signup": {},
            **_date_time_state_from_state(state),
        },
    )
    return (
        "It looks like you are a new patient. I'll help create your patient account. "
        "Please send all these details together in one message:\n"
        f"{_patient_registration_details_prompt()}"
    )


def _continue_patient_registration(
    client: Redis,
    conversation_key: str,
    phone: str,
    state: dict,
    text: str,
    db: Session,
) -> str:
    if state.get("patient_signup_step") != "details":
        return _patient_registration_details_prompt()

    field_names = {
        "full name": "full_name",
        "name": "full_name",
        "date of birth": "date_of_birth",
        "dob": "date_of_birth",
        "gender": "gender",
    }
    details = {}
    for line in text.splitlines():
        label, separator, value = line.partition(":")
        field = field_names.get(label.strip().casefold())
        if separator and field:
            details[field] = value.strip()

    if not all(field in details for field in ("full_name", "date_of_birth", "gender")):
        return (
            "Please send all required details together in one message using this format:\n"
            f"{_patient_registration_details_prompt()}"
        )

    full_name = details["full_name"]
    if not 2 <= len(full_name) <= 120:
        return "Full name must be 2 to 120 characters. Please resend all details in one message."

    try:
        date_of_birth = date.fromisoformat(details["date_of_birth"])
    except ValueError:
        return (
            "Date of birth must use YYYY-MM-DD format. Please resend all details in one message:\n"
            f"{_patient_registration_details_prompt()}"
        )
    if date_of_birth > date.today():
        return "Date of birth cannot be in the future. Please resend all details in one message."

    gender = details["gender"].casefold()
    if gender not in {
        "female",
        "male",
        "other",
        "prefer not to say",
    }:
        return (
            "Please use female, male, other, or prefer not to say for gender. "
            "Resend all details in one message."
        )

    user = _create_whatsapp_patient(
        db,
        phone,
        details["full_name"],
        date.fromisoformat(details["date_of_birth"]),
        gender,
    )
    code = issue_patient_otp(db, phone)
    if not code:
        raise HTTPException(status_code=503, detail="Unable to create a patient OTP")

    _save_state(
        client,
        conversation_key,
        {
            "stage": "awaiting_otp",
            "patient_user_id": user.id,
            **_date_time_state_from_state(state),
        },
    )
    send_whatsapp_message(f"whatsapp:{phone}", _otp_delivery_message(code))
    return (
        "Your patient account is ready. I sent a 6-digit OTP to this WhatsApp number.\n\n"
        "• Reply with the code to verify and continue.\n"
        "• It expires in 5 minutes."
    )


def _create_whatsapp_patient(
    db: Session,
    phone: str,
    full_name: str,
    date_of_birth: date,
    gender: str,
) -> User:
    user = find_active_patient(db, phone)
    if not user:
        user = User(
            role="patient",
            full_name=full_name,
            phone=phone,
            is_active=True,
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        db.add(user)
        db.flush()

    profile = db.scalar(
        select(PatientProfile).where(PatientProfile.user_id == user.id)
    )
    if not profile:
        db.add(
            PatientProfile(
                user_id=user.id,
                date_of_birth=date_of_birth,
                gender=gender,
                created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        user = find_active_patient(db, phone)
        if not user or not db.scalar(
            select(PatientProfile).where(PatientProfile.user_id == user.id)
        ):
            raise HTTPException(
                status_code=409,
                detail="Unable to create a patient account for this phone number.",
            )
    return user


def _patient_registration_details_prompt() -> str:
    return (
        "Full name: Your full name\n"
        "Date of birth: YYYY-MM-DD\n"
        "Gender: female, male, other, or prefer not to say"
    )


def _conversation_key(phone: str) -> str:
    digest = hashlib.sha256(phone.encode("utf-8")).hexdigest()
    return f"clinova:whatsapp:conversation:{digest}"


def _delivery_key(message_sid: str) -> str:
    digest = hashlib.sha256(message_sid.encode("utf-8")).hexdigest()
    return f"clinova:whatsapp:delivery:{digest}"


def _doctor_question(doctors: list[dict]) -> str:
    options = [
        f"{index}. {doctor['full_name']}"
        + (f" — {doctor['specialty']}" if doctor.get("specialty") else "")
        for index, doctor in enumerate(doctors, start=1)
    ]
    return (
        "Which doctor would you like?\n\n"
        "Reply with a number or the doctor's name:\n\n"
        + "\n".join(options)
    )


def _reschedule_appointment_question(options: list[dict]) -> str:
    if not options:
        return "You don't have any upcoming appointments to reschedule."
    return (
        "Your upcoming appointments:\n\n"
        + "\n".join(
            f"{index}. {option['label']}"
            for index, option in enumerate(options, start=1)
        )
        + "\n\nReply with the number of the appointment you want to reschedule."
    )


def _selected_doctor(message: str, state: dict, doctors: list[dict]) -> dict | None:
    if state.get("doctor_id") is not None:
        return next(
            (doctor for doctor in doctors if doctor["id"] == state["doctor_id"]),
            None,
        )

    options = state.get("doctor_options", [])
    if state.get("stage") == "awaiting_doctor" and message.strip().isdigit():
        option_index = int(message.strip()) - 1
        if 0 <= option_index < len(options):
            doctor_id = options[option_index].get("id")
            return next((doctor for doctor in doctors if doctor["id"] == doctor_id), None)

    normalized_message = _normalized_text(message)
    matches = [
        doctor
        for doctor in doctors
        if _normalized_text(doctor["full_name"]) == normalized_message
        or _normalized_text(doctor["full_name"]) in normalized_message
    ]
    return matches[0] if len(matches) == 1 else None


def _normalized_text(value: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value.casefold()).split())


def _is_booking_request(message: str) -> bool:
    return bool(re.search(r"\b(book|booking|appointment|schedule)\b", message, re.IGNORECASE))


def _is_reschedule_request(message: str) -> bool:
    return bool(
        re.search(
            r"\b(?:reschedul(?:e|ing)|change (?:my )?appointment)\b",
            message,
            re.IGNORECASE,
        )
    )


def _parse_date(message: str) -> date | None:
    text = message.casefold()
    today = date.today()
    if re.search(r"\btomorrow\b", text):
        return today + timedelta(days=1)
    if re.search(r"\btoday\b", text):
        return today

    iso_match = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", text)
    if iso_match:
        try:
            return date(*(int(part) for part in iso_match.groups()))
        except ValueError:
            return None

    numeric_match = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", text)
    if numeric_match:
        try:
            day, month, year = (int(part) for part in numeric_match.groups())
            return date(year, month, day)
        except ValueError:
            return None

    for weekday_index, weekday_name in enumerate(
        ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    ):
        if re.search(rf"\b{weekday_name}\b", text):
            days_ahead = (weekday_index - today.weekday()) % 7
            if days_ahead == 0 or re.search(r"\bnext\b", text):
                days_ahead += 7
            return today + timedelta(days=days_ahead)

    month_names = (
        "january|february|march|april|may|june|july|august|"
        "september|october|november|december|jan|feb|mar|apr|jun|"
        "jul|aug|sep|sept|oct|nov|dec"
    )
    month_match = re.search(
        rf"\b({month_names})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?\b",
        text,
    )
    if month_match:
        month_text, day_text, year_text = month_match.groups()
        formats = ("%B %d", "%b %d")
        for date_format in formats:
            try:
                parsed = datetime.strptime(f"{month_text} {day_text}", date_format).date()
                year = int(year_text) if year_text else today.year
                parsed = parsed.replace(year=year)
                if year_text is None and parsed < today:
                    parsed = parsed.replace(year=year + 1)
                return parsed
            except ValueError:
                continue
    return None


def _parse_time(message: str) -> time | None:
    text = message.casefold().replace(".", "")
    am_pm_match = re.search(
        r"\b(?:at\s*)?(\d{1,2})(?::([0-5]\d))?\s*(a\.?m\.?|p\.?m\.?)\b",
        text,
    )
    if am_pm_match:
        hour_text, minute_text, meridiem = am_pm_match.groups()
        hour = int(hour_text)
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if meridiem.startswith("p") else 0)
        return time(hour, int(minute_text or 0))

    twenty_four_hour_match = re.search(
        r"\b(?:at\s*)?([01]?\d|2[0-3]):([0-5]\d)\b",
        text,
    )
    if twenty_four_hour_match:
        return time(
            int(twenty_four_hour_match.group(1)),
            int(twenty_four_hour_match.group(2)),
        )
    return None


def _state_date(state: dict) -> date | None:
    value = state.get("appointment_date")
    try:
        return date.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None


def _state_time(state: dict) -> time | None:
    value = state.get("start_time")
    try:
        return time.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None


def _website_url(
    doctor_id: int | None = None,
    appointment_date: date | None = None,
) -> str:
    base_url = public_frontend_url()
    if doctor_id is None or appointment_date is None:
        return base_url
    query = urlencode(
        {"doctor_id": doctor_id, "date": appointment_date.isoformat()}
    )
    return f"{base_url}/?{query}"


def _welcome_message() -> str:
    return "Welcome to Clinova! How can I help you?"


def _date_time_state(message: str) -> dict:
    requested_date = _parse_date(message)
    requested_time = _parse_time(message)
    return {
        "appointment_date": requested_date.isoformat() if requested_date else None,
        "start_time": requested_time.strftime("%H:%M") if requested_time else None,
    }


def _date_time_state_from_state(state: dict) -> dict:
    return {
        "appointment_date": state.get("appointment_date"),
        "start_time": state.get("start_time"),
    }


def _booking_options() -> str:
    return (
        "I can help you book an appointment. Please choose one:\n\n"
        "1. Book on the website\n"
        "2. Book here on WhatsApp\n"
        "3. Reschedule my appointment"
    )


def _website_booking_instructions() -> str:
    url = _website_url()
    return (
        f"Book on the Clinova website:\n{url}\n\n"
        "Existing patients: sign in with your phone number and OTP.\n"
        "• Open Appointments, choose a doctor and an available slot, then confirm.\n\n"
        "New patients: choose Sign up and enter your details.\n"
        "• Verify your phone, then book from Appointments."
    )


def _otp_delivery_message(code: str) -> str:
    return (
        f"Clinova verification code: {code}\n\n"
        "• Expires in 5 minutes.\n"
        "• Do not share this code."
    )


def _is_greeting(message: str) -> bool:
    return bool(
        re.fullmatch(
            r"(hi|hello|hey|good morning|good afternoon|good evening)[!. ]*",
            message.strip().casefold(),
        )
    )


def _is_website_option(message: str) -> bool:
    return bool(
        re.fullmatch(
            r"(1|option 1|website|book on website|book on the website)[!. ]*",
            message.strip().casefold(),
        )
    )


def _is_reschedule_option(message: str) -> bool:
    return bool(
        re.fullmatch(
            r"(3|option 3|reschedule|reschedule my appointment)[!. ]*",
            message.strip().casefold(),
        )
    )


def _is_whatsapp_option(message: str) -> bool:
    return bool(
        re.fullmatch(
            r"(2|option 2|whatsapp|book here|book here on whatsapp)[!. ]*",
            message.strip().casefold(),
        )
    )


def _is_confirmation(message: str) -> bool:
    return bool(
        re.fullmatch(
            r"(yes|y|confirm|confirm booking|book it|yes please|go ahead)[.! ]*",
            message.strip().casefold(),
        )
    )


def _is_cancellation(message: str) -> bool:
    return bool(
        re.fullmatch(r"(no|n|cancel|cancel booking|stop)[.! ]*", message.strip().casefold())
    )
