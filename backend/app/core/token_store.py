import hashlib
import json
import secrets
from functools import lru_cache

from redis import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.core.security import create_access_token


class TokenStoreUnavailable(Exception):
    pass


@lru_cache
def get_redis_client() -> Redis:
    settings = get_settings()
    return Redis.from_url(
        settings.redis_url.strip() or "redis://localhost:6379/0",
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=2,
    )


def issue_token_pair(user_id: int, clinic_id: int, role: str, auth_method: str) -> dict:
    settings = get_settings()
    access_ttl = settings.access_token_expire_minutes * 60
    refresh_ttl = settings.refresh_token_expire_days * 24 * 60 * 60
    token_id = secrets.token_urlsafe(24)
    refresh_token = secrets.token_urlsafe(48)
    refresh_key = _refresh_key(refresh_token)
    access_token = create_access_token(
        str(user_id),
        clinic_id,
        role,
        auth_method=auth_method,
        token_id=token_id,
    )
    refresh_record = json.dumps({
        "sub": user_id,
        "clinic_id": clinic_id,
        "role": role,
        "auth_method": auth_method,
    })

    try:
        pipeline = get_redis_client().pipeline(transaction=True)
        pipeline.set(_access_key(token_id), str(user_id), ex=access_ttl)
        pipeline.set(refresh_key, refresh_record, ex=refresh_ttl)
        pipeline.execute()
    except (RedisError, ValueError) as exc:
        raise TokenStoreUnavailable from exc

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": access_ttl,
        "role": role,
        "clinic_id": clinic_id,
    }


def access_token_is_active(token_id: str) -> bool:
    try:
        return bool(get_redis_client().exists(_access_key(token_id)))
    except (RedisError, ValueError) as exc:
        raise TokenStoreUnavailable from exc


def consume_refresh_token(refresh_token: str) -> dict | None:
    try:
        record = get_redis_client().getdel(_refresh_key(refresh_token))
    except (RedisError, ValueError) as exc:
        raise TokenStoreUnavailable from exc

    if record is None:
        return None
    try:
        payload = json.loads(record)
    except (TypeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _access_key(token_id: str) -> str:
    return f"clinic:auth:access:{token_id}"


def _refresh_key(refresh_token: str) -> str:
    digest = hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()
    return f"clinic:auth:refresh:{digest}"
