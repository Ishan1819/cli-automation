from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session
from twilio.request_validator import RequestValidator
from twilio.twiml.messaging_response import MessagingResponse

from app.core.config import get_settings
from app.database.connection import get_db
from app.services.whatsapp_booking import (
    WhatsAppConversationUnavailable,
    handle_incoming_whatsapp,
)
from app.services.whatsapp_service import WhatsAppConfigurationError, WhatsAppDeliveryUnavailable


router = APIRouter(tags=["WhatsApp"])


@router.post("/api/whatsapp/webhook", response_class=Response)
async def whatsapp_webhook(request: Request, db: Session = Depends(get_db)) -> Response:
    settings = get_settings()
    if not settings.twilio_auth_token:
        raise HTTPException(status_code=503, detail="Twilio webhook validation is not configured")

    form = await request.form()
    signature = request.headers.get("X-Twilio-Signature", "")
    validator = RequestValidator(settings.twilio_auth_token)
    if not validator.validate(str(request.url), form, signature):
        raise HTTPException(status_code=403, detail="Invalid Twilio signature")

    sender = form.get("From")
    message_sid = form.get("MessageSid")
    if not sender or not message_sid:
        raise HTTPException(status_code=400, detail="Twilio message is missing sender or message ID")
    try:
        reply = handle_incoming_whatsapp(
            message_sid=message_sid,
            sender=sender,
            message=form.get("Body", ""),
            db=db,
        )
    except WhatsAppConversationUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail="WhatsApp conversation service is temporarily unavailable",
        ) from exc
    except (WhatsAppConfigurationError, WhatsAppDeliveryUnavailable) as exc:
        raise HTTPException(
            status_code=503,
            detail="WhatsApp message delivery is temporarily unavailable",
        ) from exc

    twiml = MessagingResponse()
    if reply:
        twiml.message(reply)
    return Response(content=str(twiml), media_type="application/xml")
