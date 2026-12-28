import hashlib
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cryptography.fernet import Fernet, InvalidToken
from google.auth.exceptions import GoogleAuthError, RefreshError
from google.auth.transport.requests import Request
from google.oauth2 import id_token
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.clinic import Clinic, User
from app.models.clinic_management import Appointment, GoogleCalendarConnection, Patient


logger = logging.getLogger(__name__)
GOOGLE_CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events"
GOOGLE_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    GOOGLE_CALENDAR_SCOPE,
]
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"
MAX_SYNC_ATTEMPTS = 8


class GoogleCalendarConfigurationError(RuntimeError):
    pass


def oauth_configuration() -> tuple[str, str, str]:
    settings = get_settings()
    values = (
        settings.google_client_id.strip(),
        settings.google_client_secret.strip(),
        settings.google_redirect_uri.strip(),
    )
    if not all(values):
        raise GoogleCalendarConfigurationError(
            "Google OAuth client ID, client secret, and redirect URI must be configured."
        )
    if settings.environment.lower() == "production" and not values[2].startswith("https://"):
        raise GoogleCalendarConfigurationError(
            "GOOGLE_REDIRECT_URI must use HTTPS in production."
        )
    return values


def token_cipher() -> Fernet:
    key = get_settings().google_token_encryption_key.strip()
    if not key:
        raise GoogleCalendarConfigurationError(
            "GOOGLE_TOKEN_ENCRYPTION_KEY must be configured to connect Google Calendar."
        )
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise GoogleCalendarConfigurationError(
            "GOOGLE_TOKEN_ENCRYPTION_KEY is invalid; configure a Fernet key."
        ) from exc


def encrypt_refresh_token(refresh_token: str) -> str:
    return token_cipher().encrypt(refresh_token.encode("utf-8")).decode("ascii")


def decrypt_refresh_token(encrypted_token: str) -> str:
    try:
        return token_cipher().decrypt(encrypted_token.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeEncodeError) as exc:
        raise GoogleCalendarConfigurationError(
            "Stored Google credentials cannot be decrypted; verify GOOGLE_TOKEN_ENCRYPTION_KEY."
        ) from exc


def create_oauth_flow(state: str | None = None) -> Flow:
    client_id, client_secret, redirect_uri = oauth_configuration()
    flow = Flow.from_client_config(
        {
            "web": {
                "client_id": client_id,
                "client_secret": client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": GOOGLE_TOKEN_URI,
                "redirect_uris": [redirect_uri],
            }
        },
        scopes=GOOGLE_SCOPES,
        state=state,
    )
    flow.redirect_uri = redirect_uri
    return flow


def verified_account_email(credentials: Credentials) -> str:
    settings = get_settings()
    if not credentials.id_token:
        raise GoogleCalendarConfigurationError(
            "Google did not return an identity token; reconnect and grant email access."
        )
    claims = id_token.verify_oauth2_token(
        credentials.id_token,
        Request(),
        settings.google_client_id,
    )
    email = claims.get("email")
    if not email or claims.get("email_verified") is not True:
        raise GoogleCalendarConfigurationError(
            "Google did not return a verified account email."
        )
    return email.lower()


def credentials_for_connection(
    db: Session,
    connection: GoogleCalendarConnection,
) -> Credentials:
    if connection.status != "connected":
        raise GoogleCalendarConfigurationError(
            "Google Calendar authorization needs to be reconnected."
        )
    client_id, client_secret, _redirect_uri = oauth_configuration()
    refresh_token = decrypt_refresh_token(connection.encrypted_refresh_token)
    access_token = (
        decrypt_refresh_token(connection.encrypted_access_token)
        if connection.encrypted_access_token
        else None
    )
    credentials = Credentials(
        token=access_token,
        refresh_token=refresh_token,
        token_uri=GOOGLE_TOKEN_URI,
        client_id=client_id,
        client_secret=client_secret,
        expiry=connection.access_token_expires_at,
        scopes=GOOGLE_SCOPES,
    )
    if not credentials.valid:
        credentials.refresh(Request())
        if credentials.token:
            connection.encrypted_access_token = encrypt_refresh_token(credentials.token)
        connection.access_token_expires_at = credentials.expiry
        if credentials.refresh_token and credentials.refresh_token != refresh_token:
            connection.encrypted_refresh_token = encrypt_refresh_token(credentials.refresh_token)
        db.commit()
    return credentials


def calendar_service(db: Session, connection: GoogleCalendarConnection):
    credentials = credentials_for_connection(db, connection)
    return build("calendar", "v3", credentials=credentials, cache_discovery=False)


def appointment_event(db: Session, appointment: Appointment) -> dict:
    patient = db.get(Patient, appointment.patient_id)
    patient_user = db.get(User, patient.user_id) if patient else None
    doctor = db.get(User, appointment.doctor_id)
    clinic = db.get(Clinic, appointment.clinic_id)
    if not patient_user or not doctor or not clinic:
        raise GoogleCalendarConfigurationError(
            "Appointment details are incomplete; Google Calendar event was not created."
        )
    location = clinic.location or get_settings().clinic_location.strip()
    if not location:
        raise GoogleCalendarConfigurationError(
            "Set the clinic location in the doctor dashboard before syncing appointments."
        )

    timezone = get_settings().clinic_timezone
    try:
        zone = ZoneInfo(timezone)
    except ZoneInfoNotFoundError as exc:
        raise GoogleCalendarConfigurationError(
            "CLINIC_TIMEZONE is invalid; configure a valid IANA timezone."
        ) from exc

    def calendar_datetime(value: datetime) -> str:
        localized = value.replace(tzinfo=zone) if value.tzinfo is None else value.astimezone(zone)
        return localized.isoformat()

    return {
        "summary": f"{clinic.name} appointment with {doctor.full_name}",
        "description": (
            f"Appointment with {doctor.full_name} at {clinic.name}.\n"
            f"Duration: {appointment.duration_minutes} minutes."
        ),
        "location": location,
        "start": {
            "dateTime": calendar_datetime(appointment.scheduled_start),
            "timeZone": timezone,
        },
        "end": {
            "dateTime": calendar_datetime(appointment.scheduled_end),
            "timeZone": timezone,
        },
        "attendees": [{"email": patient_user.email}],
    }


def deterministic_event_id(appointment: Appointment) -> str:
    source = f"{appointment.clinic_id}:{appointment.id}".encode("ascii")
    return f"a{hashlib.sha256(source).hexdigest()}"


def _record_sync_failure(
    db: Session,
    appointment: Appointment,
    *,
    message: str,
    retryable: bool,
    error_type: str,
    http_status: int | None = None,
) -> None:
    appointment.google_sync_attempts += 1
    if retryable and appointment.google_sync_attempts < MAX_SYNC_ATTEMPTS:
        appointment.google_sync_status = "retrying"
        delay_minutes = min(2 ** appointment.google_sync_attempts, 60)
        appointment.google_sync_next_attempt_at = datetime.utcnow() + timedelta(minutes=delay_minutes)
    else:
        appointment.google_sync_status = "failed"
        appointment.google_sync_next_attempt_at = None
    appointment.google_sync_last_error = message
    db.commit()
    logger.warning(
        "Google Calendar appointment sync failed "
        "(appointment_id=%s, error_type=%s, http_status=%s, retryable=%s)",
        appointment.id,
        error_type,
        http_status,
        retryable,
    )


def sync_appointment_calendar(db: Session, appointment_id: int) -> str:
    appointment = db.get(Appointment, appointment_id)
    if not appointment:
        return "missing"

    connection = db.get(GoogleCalendarConnection, appointment.clinic_id)
    if not connection or connection.status != "connected":
        if appointment.status == "cancelled" and not appointment.google_event_id:
            appointment.google_sync_status = "synced"
            appointment.google_sync_action = None
        else:
            appointment.google_sync_status = "not_connected"
            appointment.google_sync_action = None
        appointment.google_sync_next_attempt_at = None
        db.commit()
        return appointment.google_sync_status

    if appointment.status not in ("scheduled", "confirmed", "cancelled"):
        appointment.google_sync_status = "synced"
        appointment.google_sync_action = None
        appointment.google_sync_next_attempt_at = None
        db.commit()
        return "synced"

    try:
        service = calendar_service(db, connection)
        event_id = appointment.google_event_id or deterministic_event_id(appointment)
        if appointment.status == "cancelled":
            if appointment.google_event_id:
                try:
                    service.events().delete(
                        calendarId="primary",
                        eventId=appointment.google_event_id,
                        sendUpdates="all",
                    ).execute()
                except HttpError as exc:
                    if getattr(exc.resp, "status", None) != 404:
                        raise
            appointment.google_sync_status = "synced"
            appointment.google_sync_action = None
            appointment.google_sync_last_error = None
            appointment.google_sync_next_attempt_at = None
            db.commit()
            return "synced"

        event = appointment_event(db, appointment)
        event["id"] = event_id
        if appointment.google_event_id:
            try:
                service.events().update(
                    calendarId="primary",
                    eventId=event_id,
                    body=event,
                    sendUpdates="all",
                ).execute()
            except HttpError as exc:
                if getattr(exc.resp, "status", None) != 404:
                    raise
                service.events().insert(
                    calendarId="primary",
                    body=event,
                    sendUpdates="all",
                ).execute()
        else:
            try:
                service.events().insert(
                    calendarId="primary",
                    body=event,
                    sendUpdates="all",
                ).execute()
            except HttpError as exc:
                if getattr(exc.resp, "status", None) != 409:
                    raise
                service.events().update(
                    calendarId="primary",
                    eventId=event_id,
                    body=event,
                    sendUpdates="all",
                ).execute()
        appointment.google_event_id = event_id
        appointment.google_sync_status = "synced"
        appointment.google_sync_action = None
        appointment.google_sync_attempts = 0
        appointment.google_sync_next_attempt_at = None
        appointment.google_sync_last_error = None
        db.commit()
        return "synced"
    except RefreshError as exc:
        connection.status = "reauth_required"
        _record_sync_failure(
            db,
            appointment,
            message="Google authorization expired or was revoked; reconnect the clinic calendar.",
            retryable=False,
            error_type=type(exc).__name__,
        )
        return "failed"
    except HttpError as exc:
        http_status = getattr(exc.resp, "status", None)
        if http_status in (401, 403):
            connection.status = "reauth_required"
        retryable = http_status == 429 or (http_status is not None and http_status >= 500)
        _record_sync_failure(
            db,
            appointment,
            message="Google Calendar API request failed.",
            retryable=retryable,
            error_type=type(exc).__name__,
            http_status=http_status,
        )
        return appointment.google_sync_status
    except GoogleCalendarConfigurationError as exc:
        _record_sync_failure(
            db,
            appointment,
            message=str(exc),
            retryable=False,
            error_type=type(exc).__name__,
        )
        return "failed"
    except (GoogleAuthError, OSError, TimeoutError, ValueError) as exc:
        _record_sync_failure(
            db,
            appointment,
            message="Google Calendar could not sync this appointment.",
            retryable=True,
            error_type=type(exc).__name__,
        )
        return appointment.google_sync_status


def queue_appointment_calendar_sync(
    db: Session,
    appointment: Appointment,
    *,
    action: str | None = None,
) -> str:
    if appointment.status == "cancelled" and not appointment.google_event_id:
        appointment.google_sync_status = "synced"
        appointment.google_sync_action = None
        appointment.google_sync_next_attempt_at = None
        return "synced"
    appointment.google_sync_status = "pending"
    appointment.google_sync_action = action or (
        "delete" if appointment.status == "cancelled"
        else "update" if appointment.google_event_id
        else "create"
    )
    appointment.google_sync_next_attempt_at = None
    appointment.google_sync_last_error = None
    db.flush()
    return sync_appointment_calendar(db, appointment.id)


def refresh_clinic_calendar_appointments(db: Session, clinic_id: int) -> None:
    appointments = db.scalars(
        select(Appointment).where(
            Appointment.clinic_id == clinic_id,
            Appointment.status.in_(("scheduled", "confirmed", "cancelled")),
            (
                Appointment.google_event_id.is_not(None)
                | Appointment.google_sync_status.in_(("not_connected", "failed", "retrying"))
            ),
        )
    ).all()
    for appointment in appointments:
        appointment.google_sync_status = "pending"
        appointment.google_sync_action = (
            "delete" if appointment.status == "cancelled"
            else "update" if appointment.google_event_id
            else "create"
        )
        appointment.google_sync_next_attempt_at = None
        appointment.google_sync_last_error = None
    db.commit()
