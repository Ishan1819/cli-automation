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
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=2,
    )


def issue_token_pair(user_id: int, role: str) -> dict:
    settings = get_settings()
    access_ttl = settings.access_token_expire_minutes * 60
    refresh_ttl = settings.refresh_token_expire_days * 24 * 60 * 60
    access_id = secrets.token_urlsafe(24)
    refresh_token = secrets.token_urlsafe(48)
    access_token = create_access_token(user_id, role, access_id)
    refresh_record = json.dumps({
        "user_id": user_id,
        "role": role,
        "access_id": access_id,
    })

    try:
        client = get_redis_client()
        pipeline = client.pipeline(transaction=True)
        pipeline.set(_access_key(access_id), str(user_id), ex=access_ttl)
        pipeline.set(_refresh_key(refresh_token), refresh_record, ex=refresh_ttl)
        pipeline.execute()
    except (RedisError, ValueError) as exc:
        raise TokenStoreUnavailable from exc

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": access_ttl,
        "user_id": user_id,
        "role": role,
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


def revoke_access_token(token_id: str) -> None:
    try:
        get_redis_client().delete(_access_key(token_id))
    except (RedisError, ValueError) as exc:
        raise TokenStoreUnavailable from exc


def _access_key(token_id: str) -> str:
    return f"clinova:auth:access:{token_id}"


def _refresh_key(refresh_token: str) -> str:
    digest = hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()
    return f"clinova:auth:refresh:{digest}"
