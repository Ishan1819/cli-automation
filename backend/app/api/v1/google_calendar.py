import base64
import hashlib
import warnings
import logging
import secrets
from datetime import datetime, timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, status
from google.auth.exceptions import GoogleAuthError
from oauthlib.oauth2.rfc6749.errors import OAuth2Error
from pydantic import BaseModel, Field
from requests.exceptions import RequestException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from starlette.responses import RedirectResponse

from app.core.config import get_settings
from app.core.permissions import require_roles
from app.database.connection import get_db
from app.models.clinic import Clinic, User
from app.models.clinic_management import (
    Appointment,
    GoogleCalendarConnection,
    GoogleOAuthState,
)
from app.services.google_calendar_service import (
    GoogleCalendarConfigurationError,
    create_oauth_flow,
    decrypt_refresh_token,
    encrypt_refresh_token,
    oauth_configuration,
    refresh_clinic_calendar_appointments,
    token_cipher,
    verified_account_email,
)


router = APIRouter(prefix="/auth/google", tags=["Google Calendar OAuth"])
logger = logging.getLogger(__name__)
OAUTH_STATE_TTL = timedelta(minutes=10)
GOOGLE_TOKEN_REVOKE_URI = "https://oauth2.googleapis.com/revoke"


class ClinicLocationUpdate(BaseModel):
    location: str = Field(max_length=500)


def _dashboard_redirect(result: str) -> RedirectResponse:
    frontend_url = get_settings().frontend_url.rstrip("/")
    return RedirectResponse(
        f"{frontend_url}/doctor?{urlencode({'google_calendar': result})}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/connect")
def connect_google_calendar(
    user: User = Depends(require_roles("doctor")),
    db: Session = Depends(get_db),
):
    try:
        oauth_configuration()
        token_cipher()
        state = secrets.token_urlsafe(32)
        flow = create_oauth_flow(state)
    except GoogleCalendarConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    code_verifier = secrets.token_urlsafe(32)
    code_challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode("utf-8")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )

    now = datetime.utcnow()
    db.execute(delete(GoogleOAuthState).where(GoogleOAuthState.expires_at <= now))
    db.add(GoogleOAuthState(
        clinic_id=user.clinic_id,
        user_id=user.id,
        state_hash=hashlib.sha256(state.encode("utf-8")).hexdigest(),
        expires_at=now + OAUTH_STATE_TTL,
        code_verifier=code_verifier,
    ))
    db.commit()
    authorization_url, returned_state = flow.authorization_url(
        state=state,
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
        code_challenge=code_challenge,
        code_challenge_method="S256",
    )
    if returned_state != state:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to prepare Google authorization.",
        )
    return {"authorization_url": authorization_url}


@router.get("/callback")
def google_calendar_callback(
    state: str,
    code: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_db),
):
    state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
    state_record = db.scalar(
        select(GoogleOAuthState)
        .where(GoogleOAuthState.state_hash == state_hash)
        .with_for_update()
    )
    now = datetime.utcnow()
    if not state_record or state_record.expires_at <= now:
        if state_record:
            db.delete(state_record)
            db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired OAuth state.")

    user = db.get(User, state_record.user_id)
    clinic = db.get(Clinic, state_record.clinic_id)
    if not user or not user.is_active or user.role != "doctor" or user.clinic_id != state_record.clinic_id:
        db.delete(state_record)
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Clinic authorization is no longer valid.")
    if not clinic or not clinic.is_active:
        db.delete(state_record)
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Clinic is no longer active.")

    db.delete(state_record)
    db.commit()
    if error:
        logger.info("Google Calendar authorization was not completed (provider_error=%s)", error[:80])
        return _dashboard_redirect("denied")
    if not code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Google authorization code is missing.")

    try:
        flow = create_oauth_flow(state)
        flow.fetch_token(code=code, code_verifier=state_record.code_verifier)
        credentials = flow.credentials
        account_email = verified_account_email(credentials)
        existing = db.get(GoogleCalendarConnection, clinic.id)
        refresh_token = credentials.refresh_token
        if not refresh_token and existing:
            refresh_token = decrypt_refresh_token(existing.encrypted_refresh_token)
        if not refresh_token:
            raise GoogleCalendarConfigurationError(
                "Google did not issue offline access. Reconnect and approve the requested access."
            )
        access_token = getattr(credentials, "token", None)
        access_token_expiry = getattr(credentials, "expiry", None)
        if access_token_expiry and access_token_expiry.tzinfo:
            access_token_expiry = access_token_expiry.replace(tzinfo=None)

        if existing:
            existing.connected_by_user_id = user.id
            existing.account_email = account_email
            existing.encrypted_refresh_token = encrypt_refresh_token(refresh_token)
            existing.encrypted_access_token = (
                encrypt_refresh_token(access_token) if access_token else None
            )
            existing.access_token_expires_at = access_token_expiry
            existing.status = "connected"
            existing.updated_at = datetime.utcnow()
        else:
            db.add(GoogleCalendarConnection(
                clinic_id=clinic.id,
                connected_by_user_id=user.id,
                account_email=account_email,
                encrypted_refresh_token=encrypt_refresh_token(refresh_token),
                encrypted_access_token=(
                    encrypt_refresh_token(access_token) if access_token else None
                ),
                access_token_expires_at=access_token_expiry,
                status="connected",
            ))
        db.commit()
        refresh_clinic_calendar_appointments(db, clinic.id)
    except (
        GoogleAuthError,
        GoogleCalendarConfigurationError,
        OAuth2Error,
        RequestException,
        ValueError,
    ) as exc:
        db.rollback()
        logger.warning(
            "Google Calendar OAuth callback failed (error_type=%s, error=%s)",
            type(exc).__name__,
            str(exc),
        )
        return _dashboard_redirect("error")

    return _dashboard_redirect("connected")


@router.get("/status")
def google_calendar_status(
    user: User = Depends(require_roles("doctor")),
    db: Session = Depends(get_db),
):
    connection = db.get(GoogleCalendarConnection, user.clinic_id)
    clinic = db.get(Clinic, user.clinic_id)
    pending_count = db.scalar(
        select(func.count()).select_from(Appointment).where(
            Appointment.clinic_id == user.clinic_id,
            Appointment.google_sync_status.in_(("pending", "retrying")),
        )
    ) or 0
    failed_count = db.scalar(
        select(func.count()).select_from(Appointment).where(
            Appointment.clinic_id == user.clinic_id,
            Appointment.google_sync_status == "failed",
        )
    ) or 0
    return {
        "status": connection.status if connection else "disconnected",
        "connected": bool(connection and connection.status == "connected"),
        "account_email": connection.account_email if connection else None,
        "connected_at": connection.connected_at if connection else None,
        "clinic_location": clinic.location if clinic else None,
        "pending_sync_count": pending_count,
        "failed_sync_count": failed_count,
    }


@router.put("/location")
def update_clinic_location(
    payload: ClinicLocationUpdate,
    user: User = Depends(require_roles("doctor")),
    db: Session = Depends(get_db),
):
    clinic = db.get(Clinic, user.clinic_id)
    if not clinic:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clinic not found.")
    clinic.location = payload.location.strip() or None
    db.commit()
    refresh_clinic_calendar_appointments(db, clinic.id)
    return {"clinic_location": clinic.location}


@router.post("/disconnect")
def disconnect_google_calendar(
    user: User = Depends(require_roles("doctor")),
    db: Session = Depends(get_db),
):
    connection = db.get(GoogleCalendarConnection, user.clinic_id)
    if not connection:
        return {"status": "disconnected", "provider_revocation": "not_connected"}

    refresh_token = None
    try:
        refresh_token = decrypt_refresh_token(connection.encrypted_refresh_token)
    except GoogleCalendarConfigurationError as exc:
        logger.warning(
            "Google Calendar token could not be decrypted during disconnect "
            "(clinic_id=%s, error_type=%s)",
            user.clinic_id,
            type(exc).__name__,
        )
    db.delete(connection)
    db.commit()

    revocation_status = "unavailable"
    if refresh_token:
        try:
            from requests import post

            response = post(
                GOOGLE_TOKEN_REVOKE_URI,
                data={"token": refresh_token},
                timeout=10,
            )
            response.raise_for_status()
            revocation_status = "revoked"
        except RequestException as exc:
            logger.warning(
                "Google Calendar token revocation was not confirmed "
                "(clinic_id=%s, error_type=%s)",
                user.clinic_id,
                type(exc).__name__,
            )
            revocation_status = "not_confirmed"
    return {"status": "disconnected", "provider_revocation": revocation_status}
