import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.permissions import get_current_user
from app.core.security import hash_password, verify_password
from app.core.token_store import (
    TokenStoreUnavailable,
    consume_refresh_token,
    issue_token_pair,
    revoke_access_token,
)
from app.database.connection import get_db
from app.models.profiles import DoctorProfile, PatientProfile, StaffProfile
from app.models.user import User
from app.schemas.auth import (
    DoctorSignupRequest,
    LoginRequest,
    PatientSignupRequest,
    PharmacistSignupRequest,
    RefreshRequest,
    SendOtpRequest,
    TokenPairResponse,
    UserResponse,
    VerifyOtpRequest,
)
from app.services.patient_otp import (
    find_active_patient,
    issue_patient_otp,
    verify_patient_otp,
)


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["Authentication"])
STAFF_ROLES = {"doctor", "admin", "pharmacist"}
OTP_LIFETIME_MINUTES = 5


def _issue_tokens(user: User) -> dict:
    try:
        return issue_token_pair(user.id, user.role)
    except TokenStoreUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Token service unavailable",
        ) from exc


def _commit_signup(db: Session):
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with that email or phone already exists",
        ) from exc


@router.post("/patient/signup", status_code=status.HTTP_201_CREATED)
def signup_patient(payload: PatientSignupRequest, db: Session = Depends(get_db)):
    user = User(
        role="patient",
        full_name=payload.full_name,
        phone=payload.phone.strip(),
        is_active=True,
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db.add(user)
    try:
        db.flush()
        db.add(
            PatientProfile(
                user_id=user.id,
                date_of_birth=payload.date_of_birth,
                gender=payload.gender,
                blood_group=payload.blood_group,
                created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
        _commit_signup(db)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with that email or phone already exists",
        ) from exc
    return {"message": "Patient account created. Sign in with your phone to receive an OTP."}


@router.post("/doctor/signup", status_code=status.HTTP_201_CREATED)
def signup_doctor(payload: DoctorSignupRequest, db: Session = Depends(get_db)):
    user = User(
        role="doctor",
        full_name=payload.full_name,
        email=str(payload.email).lower(),
        phone=payload.phone.strip() if payload.phone else None,
        password_hash=hash_password(payload.password),
        is_active=False,
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db.add(user)
    try:
        db.flush()
        db.add(
            DoctorProfile(
                user_id=user.id,
                specialty=payload.specialty,
                qualification=payload.qualification,
                experience_years=datetime.now().year - payload.experience_start_year,
                consultation_fee=payload.consultation_fee,
                room_no=payload.room_no,
                is_active=False,
                created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
        _commit_signup(db)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with that email or phone already exists",
        ) from exc
    return {"message": "Doctor signup submitted. An administrator must activate your account before you can sign in."}


@router.post("/pharmacist/signup", status_code=status.HTTP_201_CREATED)
def signup_pharmacist(payload: PharmacistSignupRequest, db: Session = Depends(get_db)):
    user = User(
        role="pharmacist",
        full_name=payload.full_name,
        email=str(payload.email).lower(),
        phone=payload.phone.strip() if payload.phone else None,
        password_hash=hash_password(payload.password),
        is_active=False,
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db.add(user)
    try:
        db.flush()
        db.add(
            StaffProfile(
                user_id=user.id,
                staff_role="pharmacist",
                joined_on=payload.joined_on,
                is_active=False,
                created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
        _commit_signup(db)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with that email or phone already exists",
        ) from exc
    return {"message": "Pharmacist signup submitted. An administrator must activate your account before you can sign in."}


@router.post("/login", response_model=TokenPairResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == str(payload.email).lower()))
    if (
        not user
        or not user.is_active
        or user.role not in STAFF_ROLES
        or not user.password_hash
        or not verify_password(payload.password, user.password_hash)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user.last_login_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    return _issue_tokens(user)


@router.post("/send-otp")
def send_otp(payload: SendOtpRequest, db: Session = Depends(get_db)):
    phone = payload.phone
    user = find_active_patient(db, phone)
    if user:
        if get_settings().environment.casefold() != "development":
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="SMS delivery is not configured",
            )
        code = issue_patient_otp(db, phone)
        if code is None:
            raise HTTPException(status_code=503, detail="Unable to create a patient OTP")
        logger.info("OTP for %s: %s (development only)", phone, code)

    return {"message": "If an active patient account exists, an OTP was sent."}


@router.post("/verify-otp", response_model=TokenPairResponse)
def verify_otp(payload: VerifyOtpRequest, db: Session = Depends(get_db)):
    user = verify_patient_otp(db, payload.phone, payload.code)
    return _issue_tokens(user)


@router.post("/refresh", response_model=TokenPairResponse)
def refresh_tokens(payload: RefreshRequest, db: Session = Depends(get_db)):
    try:
        refresh_record = consume_refresh_token(payload.refresh_token)
    except TokenStoreUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Token service unavailable",
        ) from exc
    if not refresh_record:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")

    try:
        user_id = int(refresh_record["user_id"])
        role = refresh_record["role"]
        access_id = refresh_record["access_id"]
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")

    try:
        revoke_access_token(access_id)
    except TokenStoreUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Token service unavailable",
        ) from exc

    user = db.get(User, user_id)
    if not user or not user.is_active or user.role != role:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")
    return _issue_tokens(user)


@router.get("/me", response_model=UserResponse)
def current_user(user: User = Depends(get_current_user)):
    return user
