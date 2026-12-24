from datetime import datetime, timedelta
import hashlib
import hmac
import logging
import secrets
import smtplib
import time
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from jose import JWTError, jwt
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session
from starlette.responses import JSONResponse
from app.core.permissions import get_current_user
from app.core.security import (
    ACCESS_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    create_access_token,
    create_refresh_token,
    hash_password,
    verify_password,
)
from app.core.config import get_settings
from app.database.connection import get_db
from app.integrations.email_service import send_email
from app.models.clinic import Clinic, PatientLoginOTP, User
from app.models.clinic_management import Patient
from app.services.clinic_service import get_default_clinic
from app.schemas.auth import (
    AdminRegisterRequest,
    DoctorLoginRequest,
    DoctorRegisterRequest,
    PatientLoginRequest,
    PatientOTPVerify,
    PatientSignupRequest,
    SessionResponse,
)


router = APIRouter()
patient_router = APIRouter(prefix="/auth/patient", tags=["Patient OTP"])
doctor_router = APIRouter(prefix="/auth/doctor", tags=["Doctor Authentication"])
admin_router = APIRouter(prefix="/auth/admin", tags=["Administrator Authentication"])
session_router = APIRouter(prefix="/auth", tags=["Sessions"])
OTP_REQUEST_MESSAGE = "If the information can be verified, a sign-in code has been sent to your email."
INVALID_OTP_MESSAGE = "Invalid or expired verification code. Request a new code and use the most recent email."
logger = logging.getLogger(__name__)


def patient_otp_hash(email: str, code: str) -> str:
    secret = get_settings().secret_key.encode("utf-8")
    return hmac.new(secret, f"{email}:{code}".encode("utf-8"), hashlib.sha256).hexdigest()


def request_patient_otp(email: str, requested_name: str | None, db: Session):
    email = email.lower()
    now = datetime.utcnow()
    db.execute(
        delete(PatientLoginOTP).where(
            or_(
                PatientLoginOTP.expires_at <= now,
                PatientLoginOTP.consumed_at.is_not(None),
            )
        )
    )
    db.flush()
    user = db.scalar(select(User).where(User.email == email))

    if user and user.role != "patient":
        return {"message": OTP_REQUEST_MESSAGE}

    clinic_id = None
    full_name = requested_name.strip() if requested_name else None
    if user:
        if not user.is_active:
            return {"message": OTP_REQUEST_MESSAGE}
        clinic = db.get(Clinic, user.clinic_id)
        if not clinic or not clinic.is_active:
            return {"message": OTP_REQUEST_MESSAGE}
        clinic_id = user.clinic_id
        full_name = user.full_name
    else:
        if not full_name:
            return {"message": OTP_REQUEST_MESSAGE}
        clinic_id = get_default_clinic(
            db,
            "New patient access is temporarily unavailable.",
        ).id

    recent_otp = db.scalar(
        select(PatientLoginOTP)
        .where(PatientLoginOTP.email == email, PatientLoginOTP.consumed_at.is_(None))
        .order_by(PatientLoginOTP.created_at.desc())
        .limit(1)
    )
    if recent_otp and now - recent_otp.created_at < timedelta(seconds=60):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Please wait before requesting another code.")

    for previous in db.scalars(
        select(PatientLoginOTP).where(
            PatientLoginOTP.email == email,
            PatientLoginOTP.consumed_at.is_(None),
        )
    ):
        previous.consumed_at = now

    code = f"{secrets.randbelow(1_000_000):06d}"
    otp = PatientLoginOTP(
        email=email,
        user_id=user.id if user else None,
        clinic_id=clinic_id,
        full_name=full_name,
        code_hash=patient_otp_hash(email, code),
        expires_at=now + timedelta(minutes=5),
    )
    db.add(otp)
    db.commit()

    try:
        send_email(
            email,
            "Your patient sign-in code",
            f"Your Aetheris patient sign-in code is {code}. It expires in 5 minutes. "
            "If you did not request this code, you can ignore this message.",
        )
        logger.info("Patient OTP email handed off to SMTP server")
    except (RuntimeError, smtplib.SMTPException, OSError) as exc:
        otp.consumed_at = datetime.utcnow()
        db.commit()
        logger.error(
            "Patient OTP email delivery failed (error_type=%s, smtp_code=%s)",
            type(exc).__name__,
            getattr(exc, "smtp_code", None),
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to send a verification code. Please try again later.",
        ) from exc

    return {"message": OTP_REQUEST_MESSAGE}


@patient_router.post("/login")
def patient_login(payload: PatientLoginRequest, db: Session = Depends(get_db)):
    return request_patient_otp(str(payload.email), None, db)


@patient_router.post("/signup")
def patient_signup(payload: PatientSignupRequest, db: Session = Depends(get_db)):
    existing_user = db.scalar(select(User).where(User.email == str(payload.email).lower()))
    if existing_user and existing_user.role != "patient":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This email is registered for a clinician account. Use another email for patient access.",
        )
    return request_patient_otp(str(payload.email), payload.full_name, db)


def create_session_response(
    response: Response,
    user: User,
    auth_method: str,
    refresh_token: str | None = None,
    refresh_ttl: int | None = None,
) -> SessionResponse:
    settings = get_settings()
    access_ttl = settings.access_token_expire_minutes * 60
    cookie_refresh_ttl = refresh_ttl or settings.refresh_token_expire_days * 24 * 60 * 60
    access_token = create_access_token(
        str(user.id),
        user.clinic_id,
        user.role,
        auth_method,
        token_id=secrets.token_urlsafe(24),
    )
    if not refresh_token:
        refresh_token = create_refresh_token(str(user.id), user.clinic_id, user.role, auth_method)
    cookie_options = {
        "httponly": True,
        "secure": settings.environment.lower() == "production",
        "samesite": "lax",
        "path": "/api/v1",
    }
    response.set_cookie(ACCESS_COOKIE_NAME, access_token, max_age=access_ttl, **cookie_options)
    response.set_cookie(REFRESH_COOKIE_NAME, refresh_token, max_age=cookie_refresh_ttl, **cookie_options)
    return SessionResponse(
        user_id=user.id,
        full_name=user.full_name,
        clinic_name=user.clinic.name,
        role=user.role,
        clinic_id=user.clinic_id,
        expires_in=access_ttl,
    )


@patient_router.post("/verify-otp", response_model=SessionResponse)
def verify_patient_otp(
    payload: PatientOTPVerify,
    response: Response,
    db: Session = Depends(get_db),
):
    email = str(payload.email).lower()
    now = datetime.utcnow()
    db.execute(
        delete(PatientLoginOTP).where(
            or_(
                PatientLoginOTP.expires_at <= now,
                PatientLoginOTP.consumed_at.is_not(None),
            )
        )
    )
    db.flush()
    otp = db.scalar(
        select(PatientLoginOTP)
        .where(PatientLoginOTP.email == email, PatientLoginOTP.consumed_at.is_(None))
        .order_by(PatientLoginOTP.created_at.desc())
        .limit(1)
    )
    if not otp or otp.expires_at <= now or otp.attempts >= 5:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=INVALID_OTP_MESSAGE)

    otp.attempts += 1
    if not hmac.compare_digest(otp.code_hash, patient_otp_hash(email, payload.code)):
        if otp.attempts >= 5:
            otp.consumed_at = now
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=INVALID_OTP_MESSAGE)

    if otp.user_id:
        user = db.get(User, otp.user_id)
        if not user or user.email != email or user.role != "patient" or not user.is_active:
            db.delete(otp)
            db.commit()
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=INVALID_OTP_MESSAGE)
    else:
        user = db.scalar(select(User).where(User.email == email))
        if user and user.role != "patient":
            otp.consumed_at = now
            db.commit()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Use the clinician sign-in page.")
        if user and not user.is_active:
            otp.consumed_at = now
            db.commit()
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=INVALID_OTP_MESSAGE)
        if not user:
            clinic = db.get(Clinic, otp.clinic_id)
            if not clinic or not clinic.is_active or not otp.full_name:
                otp.consumed_at = now
                db.commit()
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Patient registration details are no longer valid.")
            user = User(
                clinic_id=clinic.id,
                email=email,
                full_name=otp.full_name,
                password_hash=hash_password(secrets.token_urlsafe(32)),
                role="patient",
            )
            db.add(user)
            db.flush()

    patient = db.scalar(select(Patient).where(Patient.clinic_id == user.clinic_id, Patient.user_id == user.id))
    if not patient:
        db.add(Patient(clinic_id=user.clinic_id, user_id=user.id))

    db.delete(otp)
    db.commit()
    return create_session_response(response, user, auth_method="email_otp")


@doctor_router.post("/register", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
def register(payload: DoctorRegisterRequest, response: Response, db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.email == str(payload.email).lower())):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    clinic = get_default_clinic(db, "Doctor registration is temporarily unavailable.")
    user = User(
        clinic_id=clinic.id,
        email=str(payload.email).lower(),
        full_name=payload.full_name,
        specialty=payload.specialty.strip() if payload.specialty else None,
        password_hash=hash_password(payload.password),
        role="doctor",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return create_session_response(response, user, auth_method="password")


def configured_admin_emails() -> set[str]:
    return {
        email.strip().lower()
        for email in get_settings().admin_emails.split(",")
        if email.strip()
    }


@admin_router.post("/register", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
def register_admin(payload: AdminRegisterRequest, response: Response, db: Session = Depends(get_db)):
    email = str(payload.email).lower()
    if email not in configured_admin_emails():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This email is not approved for administrator access")
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This email is already registered")
    clinic = get_default_clinic(db, "Administrator registration is temporarily unavailable.")
    user = User(
        clinic_id=clinic.id,
        email=email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role="admin",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return create_session_response(response, user, auth_method="password")


@admin_router.post("/login", response_model=SessionResponse)
def login_admin(payload: DoctorLoginRequest, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == str(payload.email).lower()))
    if not user or not verify_password(payload.password, user.password_hash) or user.role != "admin":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is inactive")
    return create_session_response(response, user, auth_method="password")


@doctor_router.post("/login", response_model=SessionResponse)
def login(payload: DoctorLoginRequest, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == str(payload.email).lower()))
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is inactive")
    if user.role != "doctor":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Use the sign-in page for your account type.",
        )
    return create_session_response(response, user, auth_method="password")


def clear_session_cookies(response: Response):
    response.delete_cookie(ACCESS_COOKIE_NAME, path="/api/v1", samesite="lax")
    response.delete_cookie(REFRESH_COOKIE_NAME, path="/api/v1", samesite="lax")


def invalid_refresh_response():
    response = JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={"detail": "Invalid or expired refresh token"},
    )
    clear_session_cookies(response)
    return response


@session_router.post("/refresh", response_model=SessionResponse)
def refresh_session(request: Request, response: Response, db: Session = Depends(get_db)):
    refresh_token = request.cookies.get(REFRESH_COOKIE_NAME)
    if not refresh_token:
        return invalid_refresh_response()
    try:
        session = jwt.decode(refresh_token, get_settings().secret_key, algorithms=["HS256"])
        if session.get("token_type") != "refresh":
            raise ValueError("Unexpected token type")
        user_id = int(session["sub"])
        clinic_id = int(session["clinic_id"])
        role = session["role"]
        auth_method = session["auth_method"]
        refresh_ttl = int(session["exp"] - time.time())
    except (JWTError, KeyError, TypeError, ValueError):
        return invalid_refresh_response()

    user = db.get(User, user_id)
    if (
        refresh_ttl <= 0
        or not user
        or not user.is_active
        or user.clinic_id != clinic_id
        or user.role != role
        or role not in ("doctor", "patient", "admin")
        or (role == "patient" and auth_method != "email_otp")
        or (role in ("doctor", "admin") and auth_method != "password")
    ):
        return invalid_refresh_response()
    return create_session_response(
        response,
        user,
        auth_method=auth_method,
        refresh_token=refresh_token,
        refresh_ttl=refresh_ttl,
    )


@session_router.post("/logout")
def logout(response: Response):
    clear_session_cookies(response)
    return {"message": "Signed out"}


@session_router.get("/me")
def me(user: User = Depends(get_current_user)):
    return {
        "id": user.id,
        "full_name": user.full_name,
        "email": user.email,
        "clinic_name": user.clinic.name,
        "role": user.role,
        "clinic_id": user.clinic_id,
    }


router.include_router(patient_router)
router.include_router(doctor_router)
router.include_router(admin_router)
router.include_router(session_router)
