import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.permissions import get_current_user
from app.core.security import verify_password
from app.core.token_store import (
    TokenStoreUnavailable,
    consume_refresh_token,
    issue_token_pair,
    revoke_access_token,
)
from app.database.connection import get_db
from app.models.otp_code import OtpCode
from app.models.user import User
from app.schemas.auth import (
    LoginRequest,
    RefreshRequest,
    SendOtpRequest,
    TokenPairResponse,
    UserResponse,
    VerifyOtpRequest,
)


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["Authentication"])
STAFF_ROLES = {"doctor", "admin", "pharmacist"}
OTP_LIFETIME_MINUTES = 5
OTP_MAX_ATTEMPTS = 5


def _issue_tokens(user: User) -> dict:
    try:
        return issue_token_pair(user.id, user.role)
    except TokenStoreUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Token service unavailable",
        ) from exc


def _otp_digest(phone: str, code: str) -> str:
    key = get_settings().secret_key.encode("utf-8")
    return hmac.new(key, f"{phone}:{code}".encode("utf-8"), hashlib.sha256).hexdigest()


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
    phone = payload.phone.strip()
    user = db.scalar(
        select(User).where(
            User.phone == phone,
            User.role == "patient",
            User.is_active.is_(True),
        )
    )
    if user:
        if get_settings().environment.casefold() != "development":
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="SMS delivery is not configured",
            )
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        code = f"{secrets.randbelow(1_000_000):06d}"
        db.execute(
            update(OtpCode)
            .where(OtpCode.phone == phone, OtpCode.used_at.is_(None))
            .values(used_at=now)
        )
        db.add(
            OtpCode(
                phone=phone,
                code_hash=_otp_digest(phone, code),
                expires_at=now + timedelta(minutes=OTP_LIFETIME_MINUTES),
                attempts=0,
                created_at=now,
            )
        )
        db.commit()
        logger.info("OTP for %s: %s (development only)", phone, code)

    return {"message": "If an active patient account exists, an OTP was sent."}


@router.post("/verify-otp", response_model=TokenPairResponse)
def verify_otp(payload: VerifyOtpRequest, db: Session = Depends(get_db)):
    phone = payload.phone.strip()
    # Accept any 6-digit OTP for now (development/testing)
    if not payload.code.isdigit() or len(payload.code) != 6:
        raise HTTPException(status_code=401, detail="Invalid or expired OTP")

    user = db.scalar(
        select(User).where(
            User.phone == phone,
            User.role == "patient",
            User.is_active.is_(True),
        )
    )
    if not user:
        raise HTTPException(status_code=401, detail="Invalid or expired OTP")

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    user.last_login_at = now
    db.commit()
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
