import re
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from redis.exceptions import RedisError
from sqlalchemy import select
from twilio.request_validator import RequestValidator

from app.main import app
from app.models.profiles import DoctorProfile, PatientProfile
from app.models.appointment_notifications import AppointmentNotification
from app.models.scheduling import Appointment, DoctorSchedule
from app.models.user import User
from app.services import whatsapp_service
from app.tasks import whatsapp_tasks


AUTH_TOKEN = "test-auth-token"
PATIENT_PHONE = "+919000000001"


class FakeRedis:
    def __init__(self):
        self.values = {}

    def set(self, key, value, ex=None, nx=False):
        if nx and key in self.values:
            return False
        self.values[key] = str(value)
        return True

    def get(self, key):
        return self.values.get(key)

    def delete(self, key):
        return int(self.values.pop(key, None) is not None)

    def eval(self, _script, _numkeys, key, token):
        if self.values.get(key) == token:
            del self.values[key]
            return 1
        return 0


@pytest.fixture
def whatsapp_client(auth_client, test_sessions, monkeypatch):
    appointment_date = date.today() + timedelta(days=1)
    with test_sessions() as db:
        doctor_id = db.scalar(select(DoctorProfile.id))
        db.add(
            DoctorSchedule(
                doctor_id=doctor_id,
                weekday=appointment_date.weekday(),
                start_time=time(9, 0),
                end_time=time(10, 0),
                slot_minutes=30,
                is_active=True,
                created_at=datetime.now(),
            )
        )
        db.commit()

    redis = FakeRedis()
    settings = SimpleNamespace(
        twilio_auth_token=AUTH_TOKEN,
        frontend_url="https://clinova.example",
    )
    monkeypatch.setattr("app.api.v1.whatsapp.get_settings", lambda: settings)
    monkeypatch.setattr("app.services.whatsapp_service.get_settings", lambda: settings)
    monkeypatch.setattr("app.services.whatsapp_booking.get_redis_client", lambda: redis)
    sent_messages = []

    def fake_send(to, body=None, *, content_sid=None, content_variables=None):
        sent_messages.append({
            "to": to,
            "body": body,
            "content_sid": content_sid,
            "content_variables": content_variables,
        })
        return SimpleNamespace(sid=f"SM-out-{len(sent_messages)}")

    monkeypatch.setattr("app.services.whatsapp_booking.send_whatsapp_message", fake_send)
    return auth_client, test_sessions, redis, appointment_date, sent_messages


def send_twilio_message(client, message_sid, body, sender=PATIENT_PHONE, signature=True):
    url = "http://testserver/api/whatsapp/webhook"
    form = {"From": f"whatsapp:{sender}", "Body": body, "MessageSid": message_sid}
    headers = {}
    if signature:
        headers["X-Twilio-Signature"] = RequestValidator(AUTH_TOKEN).compute_signature(url, form)
    return client.post("/api/whatsapp/webhook", data=form, headers=headers)


def test_whatsapp_booking_confirms_existing_appointment_and_deduplicates_delivery(
    whatsapp_client,
):
    client, test_sessions, _redis, appointment_date, sent_messages = whatsapp_client

    first_reply = send_twilio_message(
        client,
        "SM-first",
        "I want to book an appointment tomorrow at 9 AM.",
    )
    assert first_reply.status_code == 200
    assert "1. Book on the website" in first_reply.text
    assert "2. Book here on WhatsApp" in first_reply.text
    assert "3. Reschedule my appointment" in first_reply.text

    otp_reply = send_twilio_message(client, "SM-channel", "2")
    assert "sent a 6-digit OTP" in otp_reply.text
    assert sent_messages[-1]["to"] == f"whatsapp:{PATIENT_PHONE}"
    otp = re.search(r"\b(\d{6})\b", sent_messages[-1]["body"]).group(1)
    doctor_question = send_twilio_message(client, "SM-otp", otp)
    assert "Your phone is verified." in doctor_question.text
    assert "Which doctor would you like?" in doctor_question.text
    assert "Test Doctor" in doctor_question.text

    doctor_reply = send_twilio_message(client, "SM-doctor", "1")
    assert doctor_reply.status_code == 200
    assert "Please confirm your appointment" in doctor_reply.text
    assert "• Doctor:" in doctor_reply.text
    assert "• Date:" in doctor_reply.text
    assert "• Time:" in doctor_reply.text
    assert "9:00 AM" in doctor_reply.text

    booked_reply = send_twilio_message(client, "SM-confirm", "YES")
    assert booked_reply.status_code == 200
    assert "Your appointment is confirmed." in booked_reply.text
    assert "• Appointment ID:" in booked_reply.text
    assert "Test Doctor" in booked_reply.text
    assert appointment_date.strftime("%B") in booked_reply.text

    with test_sessions() as db:
        appointments = db.scalars(select(Appointment)).all()
        assert len(appointments) == 1
        assert f"ID: {appointments[0].id}" in booked_reply.text
        notifications = db.scalars(
            select(AppointmentNotification).where(
                AppointmentNotification.appointment_id == appointments[0].id
            )
        ).all()
        assert {item.notification_type for item in notifications} == {
            "reminder_3h",
            "reminder_30m",
        }

    duplicate_reply = send_twilio_message(client, "SM-confirm", "YES")
    assert duplicate_reply.status_code == 200
    assert "Your appointment is confirmed." in duplicate_reply.text
    repeated_confirmation = send_twilio_message(client, "SM-confirm-again", "YES")
    assert "already booked" in repeated_confirmation.text
    with test_sessions() as db:
        assert db.scalar(select(Appointment.id)) is not None
        assert len(db.scalars(select(Appointment)).all()) == 1


def test_whatsapp_patient_can_confirm_reschedule_and_remove_old_appointment(
    whatsapp_client,
):
    client, test_sessions, _redis, appointment_date, sent_messages = whatsapp_client
    second_date = appointment_date + timedelta(days=1)
    with test_sessions() as db:
        old_appointment = Appointment(
            patient_id=1,
            doctor_id=1,
            appointment_date=appointment_date,
            start_time=time(9, 0),
            status="confirmed",
            created_at=datetime.now(),
        )
        another_appointment = Appointment(
            patient_id=1,
            doctor_id=1,
            appointment_date=second_date,
            start_time=time(9, 0),
            status="confirmed",
            created_at=datetime.now(),
        )
        db.add_all([old_appointment, another_appointment])
        db.commit()
        old_appointment_id = old_appointment.id
        another_appointment_id = another_appointment.id
        db.add(
            DoctorSchedule(
                doctor_id=1,
                weekday=second_date.weekday(),
                start_time=time(9, 0),
                end_time=time(10, 0),
                slot_minutes=30,
                is_active=True,
                created_at=datetime.now(),
            )
        )
        db.commit()

    start = send_twilio_message(client, "SM-reschedule-start", "I want to reschedule my appointment")
    assert "sent a 6-digit OTP" in start.text
    otp = re.search(r"\b(\d{6})\b", sent_messages[-1]["body"]).group(1)

    options = send_twilio_message(client, "SM-reschedule-otp", otp)
    assert "Your upcoming appointments:" in options.text
    assert "Test Doctor" in options.text
    assert appointment_date.strftime("%b %d, %Y") in options.text
    assert second_date.strftime("%b %d, %Y") in options.text

    selected = send_twilio_message(client, "SM-reschedule-select", "2")
    assert "What new date and time" in selected.text
    proposed = send_twilio_message(
        client,
        "SM-reschedule-date-time",
        f"{second_date.isoformat()} at 9:30 AM",
    )
    assert "Please confirm the rescheduled appointment" in proposed.text
    assert "9:30 AM" in proposed.text

    confirmed = send_twilio_message(client, "SM-reschedule-confirm", "YES")
    assert "Your appointment has been rescheduled and confirmed." in confirmed.text
    assert "Your previous appointment has been removed." in confirmed.text

    with test_sessions() as db:
        assert db.get(Appointment, old_appointment_id) is not None
        assert db.get(Appointment, another_appointment_id) is None
        replacements = db.scalars(select(Appointment)).all()
        assert len(replacements) == 2
        replacement = next(item for item in replacements if item.id != old_appointment_id)
        assert replacement.appointment_date == second_date
        assert replacement.start_time == time(9, 30)
        reminders = db.scalars(
            select(AppointmentNotification).where(
                AppointmentNotification.appointment_id == replacement.id
            )
        ).all()
        assert {item.notification_type for item in reminders} == {
            "reminder_3h",
            "reminder_30m",
        }


def test_whatsapp_reschedule_without_upcoming_appointments(whatsapp_client):
    client, _test_sessions, _redis, _appointment_date, sent_messages = whatsapp_client
    menu = send_twilio_message(
        client,
        "SM-no-reschedule-start",
        "I want to book an appointment",
    )
    assert "3. Reschedule my appointment" in menu.text
    start = send_twilio_message(client, "SM-no-reschedule-option", "3")
    assert "sent a 6-digit OTP" in start.text
    otp = re.search(r"\b(\d{6})\b", sent_messages[-1]["body"]).group(1)

    response = send_twilio_message(client, "SM-no-reschedule-otp", otp)

    assert "don't have any upcoming appointments" in response.text


def test_whatsapp_collects_doctor_date_and_time_one_at_a_time(whatsapp_client):
    client, _test_sessions, _redis, appointment_date, sent_messages = whatsapp_client

    doctor_question = send_twilio_message(client, "SM-step-1", "I want to book an appointment")
    assert "Book here on WhatsApp" in doctor_question.text
    otp_reply = send_twilio_message(client, "SM-step-channel", "2")
    otp = re.search(r"\b(\d{6})\b", sent_messages[-1]["body"]).group(1)
    assert "sent a 6-digit OTP" in otp_reply.text
    doctor_question = send_twilio_message(client, "SM-step-otp", otp)
    assert "Which doctor would you like?" in doctor_question.text

    date_question = send_twilio_message(client, "SM-step-2", "Test Doctor")
    assert "What date would you like?" in date_question.text
    assert "YYYY-MM-DD" in date_question.text
    assert appointment_date.isoformat() in date_question.text

    time_question = send_twilio_message(client, "SM-step-3", "tomorrow")
    assert "What time would you like?" in time_question.text

    confirmation = send_twilio_message(client, "SM-step-4", "9 AM")
    assert "Please confirm your appointment" in confirmation.text
    assert appointment_date.strftime("%B") in confirmation.text


def test_whatsapp_unavailable_slot_links_to_prefilled_booking_page(whatsapp_client):
    client, _test_sessions, _redis, appointment_date, sent_messages = whatsapp_client

    first_reply = send_twilio_message(
        client,
        "SM-unavailable",
        "Please book an appointment tomorrow at 10 AM.",
    )
    assert "Book here on WhatsApp" in first_reply.text
    send_twilio_message(client, "SM-unavailable-channel", "2")
    otp = re.search(r"\b(\d{6})\b", sent_messages[-1]["body"]).group(1)
    first_reply = send_twilio_message(client, "SM-unavailable-otp", otp)
    assert "Which doctor would you like?" in first_reply.text

    reply = send_twilio_message(client, "SM-doctor-unavailable", "1")

    assert reply.status_code == 200
    assert "That time is unavailable" in reply.text
    assert "• Check live availability:" in reply.text
    assert "https://clinova.example/?doctor_id=1" in reply.text
    assert f"date={appointment_date.isoformat()}" in reply.text
    assert "9:30" not in reply.text


def test_new_whatsapp_patient_is_registered_and_sent_an_otp(whatsapp_client):
    client, test_sessions, _redis, _appointment_date, sent_messages = whatsapp_client
    sender = "+919000000077"

    intent = send_twilio_message(
        client,
        "SM-unregistered-intent",
        "Book an appointment tomorrow",
        sender=sender,
    )
    assert "Book here on WhatsApp" in intent.text

    name_question = send_twilio_message(
        client,
        "SM-unregistered-channel",
        "2",
        sender=sender,
    )
    assert "you are a new patient" in name_question.text
    assert "full name" in name_question.text
    assert "date of birth" in name_question.text.casefold()
    assert "gender" in name_question.text.casefold()
    assert "I couldn't find an active patient" not in name_question.text
    assert "blood group" not in name_question.text

    invalid_details = send_twilio_message(
        client,
        "SM-unregistered-invalid-details",
        "Full name: New WhatsApp Patient\nDate of birth: tomorrow\nGender: female",
        sender=sender,
    )
    assert "YYYY-MM-DD" in invalid_details.text
    assert sent_messages == []

    otp_reply = send_twilio_message(
        client,
        "SM-unregistered-details",
        "Full name: New WhatsApp Patient\nDate of birth: 1990-03-15\nGender: female",
        sender=sender,
    )
    assert "account is ready" in otp_reply.text
    assert "sent a 6-digit OTP" in otp_reply.text
    assert sent_messages[-1]["to"] == f"whatsapp:{sender}"

    with test_sessions() as db:
        user = db.scalar(select(User).where(User.phone == sender))
        profile = db.scalar(
            select(PatientProfile).where(PatientProfile.user_id == user.id)
        )
        assert user.full_name == "New WhatsApp Patient"
        assert profile.date_of_birth == date(1990, 3, 15)
        assert profile.gender == "female"

    code = re.search(r"\b(\d{6})\b", sent_messages[-1]["body"]).group(1)
    doctor_question = send_twilio_message(
        client,
        "SM-unregistered-otp",
        code,
        sender=sender,
    )
    assert "Your phone is verified." in doctor_question.text
    assert "Which doctor would you like?" in doctor_question.text


def test_whatsapp_hi_and_website_option_show_signup_and_booking_steps(whatsapp_client):
    client, _test_sessions, _redis, _appointment_date, _sent_messages = whatsapp_client

    welcome = send_twilio_message(client, "SM-hi", "Hi")
    assert "Welcome to Clinova! How can I help you?" in welcome.text
    assert "Book on the website" not in welcome.text
    assert "Book here on WhatsApp" not in welcome.text

    booking = send_twilio_message(client, "SM-book-after-hi", "I want to book an appointment")
    assert "1. Book on the website" in booking.text
    assert "2. Book here on WhatsApp" in booking.text
    assert "3. Reschedule my appointment" in booking.text

    website = send_twilio_message(client, "SM-website-choice", "1")
    assert "https://clinova.example" in website.text
    assert "sign in with your phone number and OTP" in website.text
    assert "choose Sign up" in website.text


def test_whatsapp_matches_legacy_local_indian_phone_number(whatsapp_client):
    client, test_sessions, _redis, _appointment_date, sent_messages = whatsapp_client
    with test_sessions() as db:
        user = db.scalar(select(User).where(User.phone == PATIENT_PHONE))
        user.phone = "9421329910"
        db.commit()

    options = send_twilio_message(
        client,
        "SM-local-phone-book",
        "I want to book an appointment",
        sender="+919421329910",
    )
    assert "2. Book here on WhatsApp" in options.text

    otp_reply = send_twilio_message(
        client,
        "SM-local-phone-option",
        "2",
        sender="+919421329910",
    )
    assert "sent a 6-digit OTP" in otp_reply.text
    assert sent_messages[-1]["to"] == "whatsapp:+919421329910"


def test_whatsapp_webhook_reports_redis_unavailable(whatsapp_client, monkeypatch):
    client, _test_sessions, _redis, _appointment_date, _sent_messages = whatsapp_client

    def unavailable_redis():
        raise RedisError("redis is unavailable")

    monkeypatch.setattr("app.services.whatsapp_booking.get_redis_client", unavailable_redis)

    response = send_twilio_message(client, "SM-redis-down", "Book an appointment")

    assert response.status_code == 503


def test_whatsapp_webhook_rejects_invalid_signature(monkeypatch):
    monkeypatch.setattr(
        "app.api.v1.whatsapp.get_settings",
        lambda: SimpleNamespace(twilio_auth_token=AUTH_TOKEN),
    )
    client = TestClient(app)

    response = client.post(
        "/api/whatsapp/webhook",
        data={
            "From": "whatsapp:+15551234567",
            "Body": "Hello",
            "MessageSid": "SM-invalid",
        },
        headers={"X-Twilio-Signature": "invalid"},
    )

    assert response.status_code == 403


def test_whatsapp_webhook_requires_configured_auth_token(monkeypatch):
    monkeypatch.setattr(
        "app.api.v1.whatsapp.get_settings",
        lambda: SimpleNamespace(twilio_auth_token=""),
    )
    client = TestClient(app)

    response = client.post("/api/whatsapp/webhook", data={"Body": "Hello"})

    assert response.status_code == 503


def test_send_whatsapp_message_uses_configured_sender(monkeypatch):
    settings = SimpleNamespace(
        twilio_account_sid="test-account-sid",
        twilio_auth_token=AUTH_TOKEN,
        twilio_whatsapp_number="whatsapp:+15557654321",
    )
    monkeypatch.setattr(whatsapp_service, "get_settings", lambda: settings)
    sent = {}

    class FakeMessages:
        def create(self, **kwargs):
            sent.update(kwargs)
            return "message-result"

    class FakeClient:
        def __init__(self, account_sid, auth_token):
            assert account_sid == settings.twilio_account_sid
            assert auth_token == settings.twilio_auth_token
            self.messages = FakeMessages()

    monkeypatch.setattr(whatsapp_service, "Client", FakeClient)

    result = whatsapp_service.send_whatsapp_message("whatsapp:+15551234567", "Test")

    assert result == "message-result"
    assert sent == {
        "from_": settings.twilio_whatsapp_number,
        "to": "whatsapp:+15551234567",
        "body": "Test",
    }


def test_public_frontend_url_rejects_localhost(monkeypatch):
    monkeypatch.setattr(
        whatsapp_service,
        "get_settings",
        lambda: SimpleNamespace(frontend_url="http://localhost:3000"),
    )

    with pytest.raises(HTTPException, match="public HTTPS FRONTEND_URL"):
        whatsapp_service.public_frontend_url()


def test_due_notification_uses_template_once(whatsapp_client, monkeypatch):
    _client, test_sessions, _redis, appointment_date, _sent_messages = whatsapp_client
    with test_sessions() as db:
        appointment = Appointment(
            patient_id=1,
            doctor_id=1,
            appointment_date=appointment_date,
            start_time=time(9, 0),
            status="confirmed",
            created_at=datetime.now(),
        )
        db.add(appointment)
        db.flush()
        db.add(
            AppointmentNotification(
                appointment_id=appointment.id,
                notification_type="reminder_3h",
                scheduled_for=datetime.now() - timedelta(seconds=1),
                status="scheduled",
                attempts=0,
                created_at=datetime.now(),
            )
        )
        db.commit()
        notification_id = db.scalar(
            select(AppointmentNotification.id).where(
                AppointmentNotification.appointment_id == appointment.id
            )
        )

    settings = SimpleNamespace(twilio_whatsapp_reminder_template_sid="HX-approved")
    monkeypatch.setattr(whatsapp_tasks, "SessionLocal", test_sessions)
    monkeypatch.setattr(whatsapp_tasks, "get_settings", lambda: settings)
    sent = []
    monkeypatch.setattr(
        whatsapp_tasks,
        "send_whatsapp_message",
        lambda to, body=None, **kwargs: sent.append((to, body, kwargs)) or SimpleNamespace(sid="SM-template"),
    )

    first = whatsapp_tasks.process_due_appointment_notifications.run()
    second = whatsapp_tasks.process_due_appointment_notifications.run()

    assert first["processed"] == [{"notification_id": notification_id, "status": "sent"}]
    assert second["processed"] == []
    assert len(sent) == 1
    assert sent[0][0] == f"whatsapp:{PATIENT_PHONE}"
    assert sent[0][2]["content_sid"] == "HX-approved"
    with test_sessions() as db:
        notification = db.get(AppointmentNotification, notification_id)
        assert notification.status == "sent"
        assert notification.provider_sid == "SM-template"
