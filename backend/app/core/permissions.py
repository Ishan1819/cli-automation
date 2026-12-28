from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.token_store import TokenStoreUnavailable, access_token_is_active
from app.database.connection import get_db
from app.models.user import User


bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized

    try:
        payload = jwt.decode(
            credentials.credentials,
            get_settings().secret_key,
            algorithms=["HS256"],
        )
        user_id = int(payload["sub"])
        role = payload["role"]
        token_id = payload["jti"]
        if payload.get("token_type") != "access":
            raise unauthorized
    except (JWTError, KeyError, TypeError, ValueError):
        raise unauthorized

    try:
        active = access_token_is_active(token_id)
    except TokenStoreUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Token service unavailable",
        ) from exc
    if not active:
        raise unauthorized

    user = db.get(User, user_id)
    if not user or not user.is_active or user.role != role:
        raise unauthorized
    return user


def require_role(required_role: str):
    def role_guard(user: User = Depends(get_current_user)) -> User:
        if user.role != required_role:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            )
        return user

    return role_guard
