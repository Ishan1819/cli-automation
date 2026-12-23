from datetime import datetime, timedelta, timezone
from jose import jwt
from passlib.context import CryptContext
from app.core.config import get_settings


pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
ACCESS_COOKIE_NAME = "clinic_access_token"
REFRESH_COOKIE_NAME = "clinic_refresh_token"


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return pwd_context.verify(password, password_hash)


def create_access_token(
    subject: str,
    clinic_id: int,
    role: str,
    auth_method: str = "password",
    token_id: str | None = None,
) -> str:
    settings = get_settings()
    expires = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_expire_minutes)
    payload = {
        "sub": subject,
        "clinic_id": clinic_id,
        "role": role,
        "auth_method": auth_method,
        "token_type": "access",
        "exp": expires,
    }
    if token_id:
        payload["jti"] = token_id
    return jwt.encode(payload, settings.secret_key, algorithm="HS256")


def create_refresh_token(subject: str, clinic_id: int, role: str, auth_method: str) -> str:
    settings = get_settings()
    expires = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_expire_days)
    payload = {
        "sub": subject,
        "clinic_id": clinic_id,
        "role": role,
        "auth_method": auth_method,
        "token_type": "refresh",
        "exp": expires,
    }
    return jwt.encode(payload, settings.secret_key, algorithm="HS256")
