import json
import ipaddress
from urllib.parse import urlsplit

from twilio.rest import Client
from twilio.base.exceptions import TwilioRestException
from twilio.rest.api.v2010.account.message import MessageInstance

from fastapi import HTTPException

from app.core.config import get_settings


class WhatsAppDeliveryUnavailable(RuntimeError):
    pass


class WhatsAppConfigurationError(RuntimeError):
    pass


def public_frontend_url() -> str:
    base_url = get_settings().frontend_url.strip().rstrip("/")
    try:
        parsed = urlsplit(base_url)
    except ValueError as exc:
        raise HTTPException(
            status_code=503,
            detail="A public HTTPS FRONTEND_URL is required for WhatsApp links",
        ) from exc
    hostname = (parsed.hostname or "").casefold()
    is_local = (
        not hostname
        or hostname == "localhost"
        or hostname.endswith((".localhost", ".local"))
    )
    try:
        is_local = is_local or not ipaddress.ip_address(hostname).is_global
    except ValueError:
        pass
    if parsed.scheme != "https" or is_local or parsed.username or parsed.password:
        raise HTTPException(
            status_code=503,
            detail="A public HTTPS FRONTEND_URL is required for WhatsApp links",
        )
    return base_url


def send_whatsapp_message(
    to: str,
    body: str | None = None,
    *,
    content_sid: str | None = None,
    content_variables: dict[str, str] | None = None,
) -> MessageInstance:
    settings = get_settings()
    if not all((
        settings.twilio_account_sid,
        settings.twilio_auth_token,
        settings.twilio_whatsapp_number,
    )):
        raise WhatsAppConfigurationError("Twilio WhatsApp credentials are not configured")
    if not content_sid and not body:
        raise ValueError("A WhatsApp message body or approved template is required")

    client = Client(settings.twilio_account_sid, settings.twilio_auth_token)
    message = {"from_": settings.twilio_whatsapp_number, "to": to}
    if content_sid:
        message["content_sid"] = content_sid
        if content_variables:
            message["content_variables"] = json.dumps(content_variables)
    else:
        message["body"] = body
    try:
        return client.messages.create(**message)
    except TwilioRestException as exc:
        raise WhatsAppDeliveryUnavailable("Twilio could not deliver a WhatsApp message") from exc
