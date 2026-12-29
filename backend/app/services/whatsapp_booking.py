import hashlib
import json
import re
import secrets
from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode

from fastapi import HTTPException
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.scheduling import list_active_doctors
from app.core.phone import normalize_phone
from app.core.token_store import get_redis_client
from app.models.profiles import DoctorProfile, PatientProfile
from app.models.scheduling import Appointment
from app.models.user import User
from app.schemas.appointments import AppointmentCreate
from app.services.appointment_booking import create_patient_appointment
from app.services.appointment_slots import available_slot_times
from app.services.patient_otp import find_active_patient, issue_patient_otp, verify_patient_otp
from app.services.whatsapp_service import public_frontend_url, send_whatsapp_message


STATE_TTL_SECONDS = 30 * 60
DELIVERY_TTL_SECONDS = 2 * 24 * 60 * 60
PROCESSING_TTL_SECONDS = 60
LOCK_TTL_SECONDS = 30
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
        "awaiting_confirmation",
        "booked",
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
                _clear_state(client, conversation_key)
                return _new_patient_instructions()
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
            _clear_state(client, conversation_key)
            return _new_patient_instructions()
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
            _clear_state(client, conversation_key)
            return _new_patient_instructions()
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
            _clear_state(client, conversation_key)
            return _new_patient_instructions()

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
            "• For example: 2026-12-30\n"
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
        "2. Book here on WhatsApp"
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


def _new_patient_instructions() -> str:
    return (
        "I couldn't find an active patient account for this WhatsApp number. "
        "Please register on the Clinova website:\n"
        "• Enter this phone number with its country code.\n"
        "• Verify your phone number.\n\n"
        f"Website: {_website_url()}"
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
