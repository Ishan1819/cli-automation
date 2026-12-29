import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.phone import normalize_phone
from app.models.otp_code import OtpCode
from app.models.user import User


OTP_LIFETIME_MINUTES = 5
OTP_MAX_ATTEMPTS = 5


def _phone_digits_expression():
    value = User.phone
    for character in (" ", "-", "(", ")", ".", "+"):
        value = func.replace(value, character, "")
    return value


def find_active_patient(db: Session, phone: str) -> User | None:
    normalized = normalize_phone(phone)
    if not normalized:
        return None
    digits = normalized[1:]
    country_code = "".join(
        character
        for character in get_settings().phone_default_country_code
        if character.isdigit()
    )
    phone_digits = _phone_digits_expression()
    phone_matches = [phone_digits == digits]
    if country_code and digits.startswith(country_code) and len(digits) - len(country_code) == 10:
        phone_matches.append(phone_digits == digits[len(country_code) :])
    phone_matches.append(
        and_(
            func.substr(phone_digits, 1, 2) == "00",
            func.substr(phone_digits, 3) == digits,
        )
    )
    return db.scalar(
        select(User).where(
            or_(*phone_matches),
            User.role == "patient",
            User.is_active.is_(True),
        )
    )


def _otp_digest(phone: str, code: str) -> str:
    key = get_settings().secret_key.encode("utf-8")
    return hmac.new(key, f"{phone}:{code}".encode("utf-8"), hashlib.sha256).hexdigest()


def _as_utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def issue_patient_otp(db: Session, phone: str) -> str | None:
    normalized = normalize_phone(phone)
    if not normalized:
        return None
    user = find_active_patient(db, normalized)
    if not user:
        return None

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.execute(
        update(OtpCode)
        .where(OtpCode.phone == normalized, OtpCode.used_at.is_(None))
        .values(used_at=now)
    )
    db.add(
        OtpCode(
            phone=normalized,
            code_hash=_otp_digest(normalized, code),
            expires_at=now + timedelta(minutes=OTP_LIFETIME_MINUTES),
            attempts=0,
            created_at=now,
        )
    )
    db.commit()
    return code


def verify_patient_otp(db: Session, phone: str, code: str) -> User:
    normalized = normalize_phone(phone)
    if not normalized or not code.isdigit() or len(code) != 6:
        raise HTTPException(status_code=401, detail="Invalid or expired OTP")

    user = find_active_patient(db, normalized)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid or expired OTP")

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    otp = db.scalar(
        select(OtpCode)
        .where(OtpCode.phone == normalized, OtpCode.used_at.is_(None))
        .order_by(OtpCode.id.desc())
        .limit(1)
    )
    if not otp or _as_utc_naive(otp.expires_at) <= now or otp.attempts >= OTP_MAX_ATTEMPTS:
        raise HTTPException(status_code=401, detail="Invalid or expired OTP")

    otp.attempts += 1
    if not hmac.compare_digest(otp.code_hash, _otp_digest(normalized, code)):
        if otp.attempts >= OTP_MAX_ATTEMPTS:
            otp.used_at = now
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid or expired OTP")

    otp.used_at = now
    user.last_login_at = now
    db.commit()
    return user
