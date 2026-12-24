import re
import smtplib
from datetime import datetime, time, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from consolidate_clinics import merge_clinic_records
from app.core.security import create_access_token, hash_password
from app.core.config import get_settings
from app.database.connection import Base, get_db
from app.main import app, apply_additive_schema_migrations
from app.models.clinic import Clinic, User
from app.models.clinic_management import (
    Appointment, Patient, PatientVisit, Reminder, WaitlistAudit, WaitlistEntry, WaitlistOffer
)


@pytest.fixture
def otp_client(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    test_session = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = test_session()
        try:
            yield db
        finally:
            db.close()

    sent_emails = []
    def redis_must_not_be_used():
        raise AssertionError("Authentication must not depend on Redis")

    monkeypatch.setattr("app.core.token_store.get_redis_client", redis_must_not_be_used)
    monkeypatch.setattr(
        "app.api.v1.auth.send_email",
        lambda recipient, subject, body: sent_emails.append((recipient, subject, body)),
    )
    monkeypatch.setattr(
        "app.api.v1.appointments.send_email",
        lambda recipient, subject, body: sent_emails.append((recipient, subject, body)),
    )
    app.dependency_overrides[get_db] = override_get_db
    with test_session() as db:
        clinic = Clinic(name="Test", slug="test-clinic")
        db.add(clinic)
        db.commit()
        clinic_id = clinic.id
    try:
        yield TestClient(app), test_session, clinic_id, sent_emails
    finally:
        app.dependency_overrides.pop(get_db, None)
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_existing_patient_can_access_their_account_with_email_otp(otp_client, capsys, caplog):
    client, test_session, clinic_id, sent_emails = otp_client
    caplog.set_level("INFO", logger="app.api.v1.auth")
    with test_session() as db:
        user = User(
            clinic_id=clinic_id,
            email="patient@example.com",
            full_name="Existing Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        )
        db.add(user)
        db.flush()
        patient = Patient(clinic_id=clinic_id, user_id=user.id)
        db.add(patient)
        db.commit()
        existing_user_id = user.id

    request = client.post("/api/v1/auth/patient/login", json={"email": "patient@example.com"})
    assert request.status_code == 200
    code = re.search(r"\b(\d{6})\b", sent_emails[0][2]).group(1)
    captured = capsys.readouterr()
    assert "[PATIENT OTP]" not in captured.out
    assert code not in captured.out
    assert "Patient OTP email handed off to SMTP server" in caplog.text
    assert "patient@example.com" not in caplog.text
    assert code not in caplog.text

    response = client.post(
        "/api/v1/auth/patient/verify-otp",
        json={"email": "patient@example.com", "code": code},
    )
    assert response.status_code == 200
    assert response.json()["role"] == "patient"
    assert response.json()["user_id"] == existing_user_id
    assert "access_token" not in response.json()
    assert "clinic_access_token=" in response.headers["set-cookie"]
    assert "httponly" in response.headers["set-cookie"].lower()

    profile = client.get("/api/v1/auth/me")
    assert profile.status_code == 200
    assert profile.json()["id"] == existing_user_id
    replay = client.post(
        "/api/v1/auth/patient/verify-otp",
        json={"email": "patient@example.com", "code": code},
    )
    assert replay.status_code == 400


def test_first_time_patient_is_created_after_email_otp_verification(otp_client):
    client, test_session, clinic_id, sent_emails = otp_client
    request = client.post(
        "/api/v1/auth/patient/signup",
        json={
            "email": "new.patient@example.com",
            "full_name": "New Patient",
        },
    )
    assert request.status_code == 200
    code = re.search(r"\b(\d{6})\b", sent_emails[0][2]).group(1)

    response = client.post(
        "/api/v1/auth/patient/verify-otp",
        json={"email": "new.patient@example.com", "code": code},
    )
    assert response.status_code == 200
    with test_session() as db:
        user = db.query(User).filter_by(email="new.patient@example.com").one()
        patient = db.query(Patient).filter_by(user_id=user.id).one()
        assert user.role == "patient"
        assert patient.clinic_id == clinic_id


def test_first_time_patient_uses_configured_default_with_multiple_clinics(otp_client):
    client, test_session, _clinic_id, sent_emails = otp_client
    with test_session() as db:
        db.add(Clinic(name="Other Clinic", slug="other-clinic"))
        db.commit()

    response = client.post(
        "/api/v1/auth/patient/signup",
        json={"email": "new.patient@example.com", "full_name": "New Patient"},
    )

    assert response.status_code == 200
    assert len(sent_emails) == 1


def test_first_time_patient_rejects_ambiguous_default_clinic(otp_client):
    client, test_session, _clinic_id, sent_emails = otp_client
    with test_session() as db:
        db.add(Clinic(name="Test", slug="duplicate-test"))
        db.commit()

    response = client.post(
        "/api/v1/auth/patient/signup",
        json={"email": "new.patient@example.com", "full_name": "New Patient"},
    )

    assert response.status_code == 503
    assert sent_emails == []


def test_patient_password_login_is_rejected(otp_client):
    client, test_session, clinic_id, _sent_emails = otp_client
    with test_session() as db:
        db.add(User(
            clinic_id=clinic_id,
            email="patient@example.com",
            full_name="Existing Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        ))
        db.commit()

    response = client.post(
        "/api/v1/auth/doctor/login",
        json={"email": "patient@example.com", "password": "OldPassword123"},
    )
    assert response.status_code == 403


def test_legacy_patient_password_registration_is_removed(otp_client):
    client, _test_session, _clinic_id, _sent_emails = otp_client
    response = client.post(
        "/api/v1/auth/register/patient",
        json={"email": "patient@example.com", "password": "OldPassword123"},
    )
    assert response.status_code == 404


def test_patient_signup_rejects_existing_doctor_email(otp_client):
    client, test_session, clinic_id, sent_emails = otp_client
    with test_session() as db:
        db.add(User(
            clinic_id=clinic_id,
            email="doctor@example.com",
            full_name="Dr. Example",
            password_hash=hash_password("SecurePassword123"),
            role="doctor",
        ))
        db.commit()

    response = client.post(
        "/api/v1/auth/patient/signup",
        json={"email": "doctor@example.com", "full_name": "Doctor Patient"},
    )

    assert response.status_code == 409
    assert sent_emails == []


def test_doctor_password_auth_uses_separate_routes_and_cookie_session(otp_client):
    client, test_session, clinic_id, _sent_emails = otp_client
    with test_session() as db:
        patient_user = User(
            clinic_id=clinic_id,
            email="patient@example.com",
            full_name="Existing Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        )
        db.add(patient_user)
        db.flush()
        patient_user_id = patient_user.id
        db.commit()
    registration = client.post(
        "/api/v1/auth/doctor/register",
        json={
            "full_name": "Dr. Example",
            "specialty": "Dentist",
            "email": "doctor@example.com",
            "password": "SecurePassword123",
        },
    )
    assert registration.status_code == 201
    assert registration.json()["role"] == "doctor"
    assert registration.json()["clinic_id"] == clinic_id
    assert client.cookies.get("clinic_access_token")
    assert client.cookies.get("clinic_refresh_token")
    with test_session() as db:
        assert db.query(Clinic).count() == 1

    login = client.post(
        "/api/v1/auth/doctor/login",
        json={"email": "doctor@example.com", "password": "SecurePassword123"},
    )
    assert login.status_code == 200
    assert login.json()["role"] == "doctor"
    assert "access_token" not in login.json()
    patient_token = create_access_token(
        str(patient_user_id),
        clinic_id,
        "patient",
        auth_method="email_otp",
    )
    client.cookies.set("clinic_access_token", patient_token, path="/api/v1")
    visible_doctors = client.get("/api/v1/doctors/")
    assert visible_doctors.status_code == 200
    assert visible_doctors.json() == [{
        "id": registration.json()["user_id"],
        "full_name": "Dr. Example",
        "email": "doctor@example.com",
        "specialty": "Dentist",
    }]
    assert client.post("/api/v1/auth/register", json={}).status_code == 404
    assert client.post("/api/v1/auth/login", json={}).status_code == 404


def test_clinic_consolidation_moves_existing_doctors_to_the_default_clinic(otp_client):
    _client, test_session, clinic_id, _sent_emails = otp_client
    with test_session() as db:
        other_clinic = Clinic(name="Clinic1", slug="clinic1")
        db.add(other_clinic)
        db.flush()
        doctor = User(
            clinic_id=other_clinic.id,
            email="doctor@example.com",
            full_name="Dr. Example",
            password_hash=hash_password("SecurePassword123"),
            role="doctor",
        )
        db.add(doctor)
        db.flush()
        doctor_id = doctor.id

        merge_clinic_records(db, clinic_id)

        assert db.query(Clinic).count() == 1
        assert db.get(User, doctor_id).clinic_id == clinic_id


def test_refresh_uses_cookie_session_without_redis(otp_client):
    client, test_session, clinic_id, sent_emails = otp_client
    with test_session() as db:
        db.add(User(
            clinic_id=clinic_id,
            email="patient@example.com",
            full_name="Existing Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        ))
        db.commit()

    client.post("/api/v1/auth/patient/login", json={"email": "patient@example.com"})
    code = re.search(r"\b(\d{6})\b", sent_emails[0][2]).group(1)
    session = client.post(
        "/api/v1/auth/patient/verify-otp",
        json={"email": "patient@example.com", "code": code},
    ).json()
    old_access_token = client.cookies.get("clinic_access_token")

    refreshed_response = client.post("/api/v1/auth/refresh")
    assert refreshed_response.status_code == 200
    refreshed = refreshed_response.json()
    assert refreshed["role"] == session["role"] == "patient"
    assert client.cookies.get("clinic_access_token") != old_access_token
    profile = client.get("/api/v1/auth/me")
    assert profile.status_code == 200


def test_logout_clears_session_cookies(otp_client):
    client, test_session, clinic_id, sent_emails = otp_client
    with test_session() as db:
        db.add(User(
            clinic_id=clinic_id,
            email="patient@example.com",
            full_name="Existing Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        ))
        db.commit()
    client.post("/api/v1/auth/patient/login", json={"email": "patient@example.com"})
    code = re.search(r"\b(\d{6})\b", sent_emails[0][2]).group(1)
    client.post(
        "/api/v1/auth/patient/verify-otp",
        json={"email": "patient@example.com", "code": code},
    )

    response = client.post("/api/v1/auth/logout")

    assert response.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401


def test_appointment_availability_uses_fifteen_minute_slots_and_marks_conflicts(otp_client):
    client, test_session, clinic_id, sent_emails = otp_client
    appointment_date = datetime.now().date() + timedelta(days=2)
    with test_session() as db:
        patient_user = User(
            clinic_id=clinic_id,
            email="patient@example.com",
            full_name="Existing Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        )
        doctor = User(
            clinic_id=clinic_id,
            email="doctor@example.com",
            full_name="Dr. Example",
            password_hash=hash_password("SecurePassword123"),
            role="doctor",
        )
        db.add_all([patient_user, doctor])
        db.flush()
        patient = Patient(clinic_id=clinic_id, user_id=patient_user.id)
        db.add(patient)
        db.flush()
        db.add(Appointment(
            clinic_id=clinic_id,
            patient_id=patient.id,
            doctor_id=doctor.id,
            scheduled_start=datetime.combine(appointment_date, datetime.min.time()).replace(hour=9),
            scheduled_end=datetime.combine(appointment_date, datetime.min.time()).replace(hour=9, minute=15),
            duration_minutes=15,
            status="scheduled",
        ))
        patient_user_id = patient_user.id
        doctor_id = doctor.id
        db.commit()
    token = create_access_token(str(patient_user_id), clinic_id, "patient", auth_method="email_otp")
    client.cookies.set("clinic_access_token", token, path="/api/v1")

    response = client.get(
        "/api/v1/appointments/availability",
        params={"doctor_id": doctor_id, "date": appointment_date.isoformat()},
    )

    assert response.status_code == 200
    result = {slot["start"][11:16]: slot["available"] for slot in response.json()["slots"]}
    assert response.json()["interval_minutes"] == 15
    assert result["09:00"] is False
    assert result["09:15"] is True
    assert result["09:30"] is True

    invalid_booking = client.post(
        "/api/v1/appointments/",
        json={
            "patient_id": 0,
            "doctor_id": doctor_id,
            "scheduled_start": f"{appointment_date.isoformat()}T09:10:00",
            "duration_minutes": 30,
        },
    )
    assert invalid_booking.status_code == 400
    assert "15-minute interval" in invalid_booking.json()["detail"]

    booking = client.post(
        "/api/v1/appointments/",
        json={
            "patient_id": 0,
            "doctor_id": doctor_id,
            "scheduled_start": f"{appointment_date.isoformat()}T09:30:00",
            "duration_minutes": 15,
        },
    )
    assert booking.status_code == 201
    assert booking.json()["scheduled_start"].startswith(appointment_date.isoformat())
    assert booking.json()["confirmation_email_status"] == "sent"
    assert sent_emails == [(
        "patient@example.com",
        "Appointment confirmed - Test",
        "Hello Existing Patient,\n\n"
        "Your appointment at Test is confirmed.\n"
        "Doctor: Dr. Example\n"
        f"Date and time: {datetime.combine(appointment_date, time(9, 30)).strftime('%A, %B %d, %Y at %I:%M %p')}\n"
        "Duration: 15 minutes\n\n"
        "If you need to change your appointment, please contact the clinic.",
    )]
    with test_session() as db:
        confirmation = db.query(Reminder).filter_by(
            appointment_id=booking.json()["id"],
            reminder_type="appointment_confirmation",
        ).one()
        assert confirmation.status == "sent"

    refreshed = client.get(
        "/api/v1/appointments/availability",
        params={"doctor_id": doctor_id, "date": appointment_date.isoformat()},
    )
    refreshed_slots = {slot["start"][11:16]: slot["available"] for slot in refreshed.json()["slots"]}
    assert refreshed_slots["09:30"] is False
    assert refreshed_slots["09:45"] is True


def test_appointment_is_booked_when_confirmation_email_fails(otp_client, monkeypatch, caplog):
    client, test_session, clinic_id, _sent_emails = otp_client
    appointment_date = datetime.now().date() + timedelta(days=2)
    with test_session() as db:
        patient_user = User(
            clinic_id=clinic_id,
            email="patient@example.com",
            full_name="Existing Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        )
        doctor = User(
            clinic_id=clinic_id,
            email="doctor@example.com",
            full_name="Dr. Example",
            password_hash=hash_password("SecurePassword123"),
            role="doctor",
        )
        db.add_all([patient_user, doctor])
        db.flush()
        patient = Patient(clinic_id=clinic_id, user_id=patient_user.id)
        db.add(patient)
        patient_user_id = patient_user.id
        doctor_id = doctor.id
        db.commit()
    token = create_access_token(str(patient_user_id), clinic_id, "patient", auth_method="email_otp")
    client.cookies.set("clinic_access_token", token, path="/api/v1")

    def reject_email(*_args):
        raise smtplib.SMTPAuthenticationError(535, b"Authentication failed")

    monkeypatch.setattr("app.api.v1.appointments.send_email", reject_email)
    caplog.set_level("ERROR", logger="app.api.v1.appointments")

    response = client.post(
        "/api/v1/appointments/",
        json={
            "patient_id": 0,
            "doctor_id": doctor_id,
            "scheduled_start": f"{appointment_date.isoformat()}T10:00:00",
            "duration_minutes": 30,
        },
    )

    assert response.status_code == 201
    assert response.json()["confirmation_email_status"] == "pending_retry"
    assert "error_type=SMTPAuthenticationError" in caplog.text
    assert "patient@example.com" not in caplog.text
    with test_session() as db:
        confirmation = db.query(Reminder).filter_by(
            appointment_id=response.json()["id"],
            reminder_type="appointment_confirmation",
        ).one()
        assert confirmation.status == "scheduled"
        assert confirmation.last_error == "SMTPAuthenticationError"


def test_patient_queue_returns_appointment_token_without_other_patient_details(otp_client):
    client, test_session, clinic_id, _sent_emails = otp_client
    now = datetime.now()
    own_start = datetime.combine(now.date(), time(12, 0))
    if own_start < now:
        own_start = now.replace(second=0, microsecond=0)
    earlier_start = own_start - timedelta(minutes=30)
    with test_session() as db:
        patient_user = User(
            clinic_id=clinic_id,
            email="patient@example.com",
            full_name="Existing Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        )
        other_user = User(
            clinic_id=clinic_id,
            email="other.patient@example.com",
            full_name="Other Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        )
        doctor = User(
            clinic_id=clinic_id,
            email="doctor@example.com",
            full_name="Dr. Example",
            password_hash=hash_password("SecurePassword123"),
            role="doctor",
        )
        db.add_all([patient_user, other_user, doctor])
        db.flush()
        patient = Patient(clinic_id=clinic_id, user_id=patient_user.id)
        other_patient = Patient(clinic_id=clinic_id, user_id=other_user.id)
        db.add_all([patient, other_patient])
        db.flush()
        db.add_all([
            Appointment(
                clinic_id=clinic_id,
                patient_id=other_patient.id,
                doctor_id=doctor.id,
                scheduled_start=earlier_start,
                scheduled_end=earlier_start + timedelta(minutes=30),
                duration_minutes=30,
                status="scheduled",
            ),
            Appointment(
                clinic_id=clinic_id,
                patient_id=patient.id,
                doctor_id=doctor.id,
                scheduled_start=own_start,
                scheduled_end=own_start + timedelta(minutes=30),
                duration_minutes=30,
                status="scheduled",
            ),
        ])
        patient_user_id = patient_user.id
        db.commit()
    token = create_access_token(str(patient_user_id), clinic_id, "patient", auth_method="email_otp")
    client.cookies.set("clinic_access_token", token, path="/api/v1")

    response = client.get("/api/v1/appointments/queue")

    assert response.status_code == 200
    assert len(response.json()["entries"]) == 1
    entry = response.json()["entries"][0]
    assert entry["token_number"] == 2
    assert "patient_name" not in entry


def test_patient_password_session_token_cannot_access_patient_data(otp_client):
    client, test_session, clinic_id, _sent_emails = otp_client
    with test_session() as db:
        user = User(
            clinic_id=clinic_id,
            email="patient@example.com",
            full_name="Existing Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        )
        db.add(user)
        db.commit()
        token = create_access_token(str(user.id), clinic_id, "patient")

    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401


def test_doctor_can_save_and_update_appointment_visit_notes(otp_client):
    client, test_session, clinic_id, _sent_emails = otp_client
    with test_session() as db:
        patient_user = User(
            clinic_id=clinic_id,
            email="patient@example.com",
            full_name="Existing Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        )
        doctor = User(
            clinic_id=clinic_id,
            email="doctor@example.com",
            full_name="Dr. Example",
            password_hash=hash_password("SecurePassword123"),
            role="doctor",
        )
        db.add_all([patient_user, doctor])
        db.flush()
        patient = Patient(clinic_id=clinic_id, user_id=patient_user.id)
        db.add(patient)
        db.flush()
        appointment = Appointment(
            clinic_id=clinic_id,
            patient_id=patient.id,
            doctor_id=doctor.id,
            scheduled_start=datetime(2026, 12, 24, 10, 0),
            scheduled_end=datetime(2026, 12, 24, 10, 30),
            duration_minutes=30,
            status="scheduled",
        )
        db.add(appointment)
        db.flush()
        db.add_all([
            PatientVisit(
                clinic_id=clinic_id,
                patient_id=patient.id,
                doctor_id=doctor.id,
                appointment_id=None,
                created_by_id=doctor.id,
                visit_datetime=datetime(2026, 1, 1) + timedelta(days=index),
                title=f"Previous visit {index}",
                consultation_notes=f"Notes {index}",
            )
            for index in range(11)
        ])
        db.commit()
        patient_id = patient.id
        appointment_id = appointment.id
        doctor_id = doctor.id

    token = create_access_token(str(doctor_id), clinic_id, "doctor")
    client.cookies.set("clinic_access_token", token, path="/api/v1")
    saved = client.post(
        "/api/v1/visits/",
        json={
            "patient_id": patient_id,
            "appointment_id": appointment_id,
            "title": "Follow-up consultation",
            "consultation_notes": "Symptoms have improved.",
        },
    )
    assert saved.status_code == 201
    visit_id = saved.json()["id"]
    assert saved.json()["title"] == "Follow-up consultation"

    updated = client.put(
        f"/api/v1/visits/{visit_id}",
        json={
            "title": "Follow-up consultation",
            "consultation_notes": "Symptoms have improved; continue treatment.",
        },
    )
    assert updated.status_code == 200
    history = client.get(f"/api/v1/patients/{patient_id}")
    assert history.status_code == 200
    visits = history.json()["visits"]
    assert len(visits) == 10
    assert visits[0]["appointment_id"] == appointment_id
    assert visits[0]["title"] == "Follow-up consultation"
    assert visits[0]["consultation_notes"] == (
        "Symptoms have improved; continue treatment."
    )
    assert "Previous visit 0" not in [visit["title"] for visit in visits]
    assert "Previous visit 1" not in [visit["title"] for visit in visits]
    with test_session() as db:
        assert db.query(PatientVisit).count() == 12


def test_additive_migration_adds_visit_title_to_existing_database():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE patient_visits (id INTEGER PRIMARY KEY)")
        connection.exec_driver_sql(
            "CREATE TABLE waitlist_entries (id INTEGER PRIMARY KEY, status TEXT, duration_minutes INTEGER)"
        )
        connection.exec_driver_sql(
            "CREATE TABLE waitlist_offers (id INTEGER PRIMARY KEY, waitlist_entry_id INTEGER, status TEXT)"
        )
        connection.exec_driver_sql("CREATE TABLE waitlist_audit (id INTEGER PRIMARY KEY)")
        connection.exec_driver_sql(
            "INSERT INTO waitlist_entries (id, status) VALUES (1, 'active'), (2, 'converted'), (3, 'cancelled')"
        )
        connection.exec_driver_sql(
            """
            INSERT INTO waitlist_offers (id, waitlist_entry_id, status)
            VALUES (1, 1, 'pending'), (2, 2, 'declined'), (3, 3, 'superseded')
            """
        )
        apply_additive_schema_migrations(connection)
        apply_additive_schema_migrations(connection)
        columns = {column["name"] for column in inspect(connection).get_columns("patient_visits")}
        assert "title" in columns
        assert connection.exec_driver_sql(
            "SELECT status FROM waitlist_entries ORDER BY id"
        ).scalars().all() == ["offer_sent", "booked", "left"]
        assert connection.exec_driver_sql(
            "SELECT status FROM waitlist_offers ORDER BY id"
        ).scalars().all() == ["offer_sent", "rejected", "expired"]
        assert connection.exec_driver_sql(
            "SELECT duration_minutes FROM waitlist_entries WHERE id = 1"
        ).scalar_one() == 15
        assert connection.exec_driver_sql(
            "SELECT duration_minutes FROM waitlist_offers WHERE id = 1"
        ).scalar_one() == 15
        assert "duration_minutes" in {
            column["name"] for column in inspect(connection).get_columns("waitlist_offers")
        }
        assert "response_token_hash" in {
            column["name"] for column in inspect(connection).get_columns("waitlist_offers")
        }
    engine.dispose()


def seed_cancellation_scenario(test_session, clinic_id, waitlist_count):
    with test_session() as db:
        doctor = User(
            clinic_id=clinic_id,
            email="scenario.doctor@example.com",
            full_name="Dr. Scenario",
            password_hash=hash_password("SecurePassword123"),
            role="doctor",
        )
        cancelled_patient_user = User(
            clinic_id=clinic_id,
            email="cancelled.patient@example.com",
            full_name="Cancelling Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        )
        db.add_all([doctor, cancelled_patient_user])
        db.flush()
        cancelled_patient = Patient(clinic_id=clinic_id, user_id=cancelled_patient_user.id)
        db.add(cancelled_patient)
        db.flush()
        waitlist = []
        for index in range(waitlist_count):
            account = User(
                clinic_id=clinic_id,
                email=f"waiting{index}@example.com",
                full_name=f"Waiting Patient {index}",
                password_hash=hash_password("OldPassword123"),
                role="patient",
            )
            db.add(account)
            db.flush()
            patient = Patient(clinic_id=clinic_id, user_id=account.id)
            db.add(patient)
            db.flush()
            entry = WaitlistEntry(
                clinic_id=clinic_id,
                patient_id=patient.id,
                doctor_id=doctor.id,
                duration_minutes=15,
                priority=index + 1,
                status="waiting",
            )
            db.add(entry)
            waitlist.append((account.id, patient.id, entry))
        slot_start = (datetime.now() + timedelta(days=3)).replace(
            hour=10, minute=0, second=0, microsecond=0
        )
        appointment = Appointment(
            clinic_id=clinic_id,
            patient_id=cancelled_patient.id,
            doctor_id=doctor.id,
            scheduled_start=slot_start,
            scheduled_end=slot_start + timedelta(minutes=15),
            duration_minutes=15,
            status="scheduled",
        )
        db.add(appointment)
        db.commit()
        return {
            "doctor_id": doctor.id,
            "patient_id": cancelled_patient.id,
            "patient_user_id": cancelled_patient_user.id,
            "appointment_id": appointment.id,
            "slot_start": slot_start,
            "waitlist": [(user_id, patient_id, entry.id) for user_id, patient_id, entry in waitlist],
        }


def set_test_session(client, user_id, clinic_id, role):
    client.cookies.set(
        "clinic_access_token",
        create_access_token(
            str(user_id),
            clinic_id,
            role,
            auth_method="email_otp" if role == "patient" else "password",
        ),
        path="/api/v1",
    )


def test_waitlist_join_shows_doctor_position_and_excludes_booked_patients(otp_client):
    client, test_session, clinic_id, _sent_emails = otp_client
    with test_session() as db:
        doctor = User(
            clinic_id=clinic_id,
            email="waitlist.doctor@example.com",
            full_name="Dr. Waitlist",
            password_hash=hash_password("SecurePassword123"),
            role="doctor",
        )
        waiting_user = User(
            clinic_id=clinic_id,
            email="waiting.patient@example.com",
            full_name="Waiting Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        )
        booked_user = User(
            clinic_id=clinic_id,
            email="booked.patient@example.com",
            full_name="Booked Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        )
        joining_user = User(
            clinic_id=clinic_id,
            email="joining.patient@example.com",
            full_name="Joining Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        )
        db.add_all([doctor, waiting_user, booked_user, joining_user])
        db.flush()
        patients = [
            Patient(clinic_id=clinic_id, user_id=account.id)
            for account in (waiting_user, booked_user, joining_user)
        ]
        db.add_all(patients)
        db.flush()
        db.add_all([
            WaitlistEntry(
                clinic_id=clinic_id,
                patient_id=patients[0].id,
                doctor_id=doctor.id,
                status="waiting",
                priority=1,
            ),
            WaitlistEntry(
                clinic_id=clinic_id,
                patient_id=patients[1].id,
                doctor_id=doctor.id,
                status="waiting",
                priority=2,
            ),
        ])
        appointment_start = datetime.now() + timedelta(days=1)
        db.add(Appointment(
            clinic_id=clinic_id,
            patient_id=patients[1].id,
            doctor_id=doctor.id,
            scheduled_start=appointment_start,
            scheduled_end=appointment_start + timedelta(minutes=15),
            duration_minutes=15,
            status="confirmed",
        ))
        db.commit()
        doctor_id = doctor.id
        booked_user_id = booked_user.id
        joining_user_id = joining_user.id

    set_test_session(client, booked_user_id, clinic_id, "patient")
    assert client.get("/api/v1/waitlist/my").json() == []
    rejected = client.post(
        "/api/v1/waitlist/join",
        json={"doctor_id": doctor_id, "duration_minutes": 15},
    )
    assert rejected.status_code == 409

    set_test_session(client, joining_user_id, clinic_id, "patient")
    joined = client.post(
        "/api/v1/waitlist/join",
        json={"doctor_id": doctor_id, "duration_minutes": 15},
    )
    assert joined.status_code == 200
    assert joined.json()["doctor_name"] == "Dr. Waitlist"
    assert joined.json()["queue_number"] == 2
    assert joined.json()["queue_size"] == 2
    assert client.get("/api/v1/waitlist/my").json() == [joined.json()]
    set_test_session(client, doctor_id, clinic_id, "doctor")
    assert client.get("/api/v1/waitlist/stats").json()["active_entries"] == 2


def test_admin_registration_is_allowlisted(otp_client, monkeypatch):
    client, _test_session, _clinic_id, _sent_emails = otp_client
    settings = get_settings()
    monkeypatch.setattr(settings, "admin_emails", "approved.admin@example.com")
    rejected = client.post(
        "/api/v1/auth/admin/register",
        json={
            "full_name": "Unapproved Admin",
            "email": "not-approved@example.com",
            "password": "SecureAdminPassword123",
        },
    )
    assert rejected.status_code == 403

    registered = client.post(
        "/api/v1/auth/admin/register",
        json={
            "full_name": "Approved Admin",
            "email": "approved.admin@example.com",
            "password": "SecureAdminPassword123",
        },
    )
    assert registered.status_code == 201
    assert registered.json()["role"] == "admin"
    login = client.post(
        "/api/v1/auth/admin/login",
        json={"email": "approved.admin@example.com", "password": "SecureAdminPassword123"},
    )
    assert login.status_code == 200
    assert login.json()["role"] == "admin"
    doctor_login = client.post(
        "/api/v1/auth/doctor/login",
        json={"email": "approved.admin@example.com", "password": "SecureAdminPassword123"},
    )
    assert doctor_login.status_code == 403


def test_cancellation_offer_acceptance_books_and_notifies(otp_client, monkeypatch):
    client, test_session, clinic_id, _sent_emails = otp_client
    scenario = seed_cancellation_scenario(test_session, clinic_id, 1)
    sent_offers = []
    monkeypatch.setattr(
        "app.services.notification_service.notification_provider.send_email",
        lambda *message: sent_offers.append(message),
    )
    confirmation_emails = []
    monkeypatch.setattr(
        "app.services.appointment_service.send_email",
        lambda *message: confirmation_emails.append(message),
    )
    set_test_session(client, scenario["patient_user_id"], clinic_id, "patient")
    cancelled = client.post(
        f"/api/v1/appointments/{scenario['appointment_id']}/cancel",
        json={"reason": "Schedule changed"},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["waitlist_offer_notification"] == "sent"
    assert len(sent_offers) == 1
    html_body = sent_offers[0][3]
    assert "Yes, book it" in html_body
    assert "No, decline" in html_body
    email_token = re.search(
        r"waitlist/respond\?token=([^&\"]+)&amp;action=accept",
        html_body,
    ).group(1)

    with test_session() as db:
        offer = db.query(WaitlistOffer).one()
        entry = db.get(WaitlistEntry, scenario["waitlist"][0][2])
        assert offer.status == "offer_sent"
        assert entry.status == "offer_sent"
        assert offer.response_token_hash
        offer_id = offer.id

    availability = client.get(
        "/api/v1/appointments/availability",
        params={
            "doctor_id": scenario["doctor_id"],
            "date": scenario["slot_start"].date().isoformat(),
        },
    )
    offered_slot = next(
        item for item in availability.json()["slots"]
        if item["start"] == scenario["slot_start"].isoformat()
    )
    assert offered_slot["available"] is False
    assert offered_slot["waitlist_offer"] is True

    waiting_user_id, waiting_patient_id, entry_id = scenario["waitlist"][0]
    set_test_session(client, waiting_user_id, clinic_id, "patient")
    queue_tile = client.get("/api/v1/waitlist/my").json()[0]
    assert queue_tile["doctor_name"] == "Dr. Scenario"
    assert queue_tile["queue_number"] == 1
    accepted = client.post(
        "/api/v1/waitlist/email-response",
        json={"token": email_token, "action": "accept"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "accepted"
    assert len(confirmation_emails) == 1
    assert "Appointment confirmed" in confirmation_emails[0][1]
    repeated_response = client.post(
        "/api/v1/waitlist/email-response",
        json={"token": email_token, "action": "accept"},
    )
    assert repeated_response.status_code == 200
    assert repeated_response.json()["appointment_id"] == accepted.json()["appointment_id"]
    with test_session() as db:
        offer = db.get(WaitlistOffer, offer_id)
        entry = db.get(WaitlistEntry, entry_id)
        appointment = db.get(Appointment, accepted.json()["appointment_id"])
        reminders = db.query(Reminder).filter_by(appointment_id=appointment.id).all()
        audits = db.query(WaitlistAudit).filter_by(appointment_id=appointment.id).all()
        assert offer.status == "accepted"
        assert offer.appointment_id == appointment.id
        assert entry.status == "booked"
        assert appointment.status == "confirmed"
        assert appointment.patient_id == waiting_patient_id
        assert {reminder.reminder_type for reminder in reminders} == {
            "appointment_confirmation", "appointment_upcoming", "appointment_one_hour_before",
        }
        assert any(item.action == "accepted" for item in audits)
    assert client.get("/api/v1/waitlist/my").json() == []


def test_patient_can_accept_waitlist_offer_from_the_patient_portal(otp_client):
    client, test_session, clinic_id, _sent_emails = otp_client
    scenario = seed_cancellation_scenario(test_session, clinic_id, 1)
    set_test_session(client, scenario["patient_user_id"], clinic_id, "patient")
    cancelled = client.post(f"/api/v1/appointments/{scenario['appointment_id']}/cancel")
    assert cancelled.status_code == 200
    with test_session() as db:
        offer = db.query(WaitlistOffer).one()
        offer_id = offer.id

    waiting_user_id = scenario["waitlist"][0][0]
    set_test_session(client, waiting_user_id, clinic_id, "patient")
    response = client.post(f"/api/v1/waitlist/offers/{offer_id}/accept")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "accepted"
    with test_session() as db:
        appointment = db.get(Appointment, response.json()["appointment_id"])
        assert appointment.duration_minutes == 15
        assert appointment.scheduled_end - appointment.scheduled_start == timedelta(minutes=15)


def test_rejected_then_expired_offers_advance_and_release_slot(otp_client, monkeypatch):
    client, test_session, clinic_id, _sent_emails = otp_client
    scenario = seed_cancellation_scenario(test_session, clinic_id, 3)
    monkeypatch.setattr(
        "app.services.notification_service.notification_provider.send_email",
        lambda *_message: None,
    )
    set_test_session(client, scenario["patient_user_id"], clinic_id, "patient")
    assert client.post(f"/api/v1/appointments/{scenario['appointment_id']}/cancel").status_code == 200

    first_user_id, _first_patient_id, _first_entry_id = scenario["waitlist"][0]
    set_test_session(client, first_user_id, clinic_id, "patient")
    first_offer = client.get("/api/v1/waitlist/offers").json()[0]
    assert first_offer["status"] == "offer_sent"
    rejected = client.post(f"/api/v1/waitlist/offers/{first_offer['id']}/decline")
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    second_user_id, _second_patient_id, _second_entry_id = scenario["waitlist"][1]
    set_test_session(client, second_user_id, clinic_id, "patient")
    with test_session() as db:
        second_offer = db.query(WaitlistOffer).filter_by(status="offer_sent").one()
        second_offer.expires_at = datetime.utcnow() - timedelta(seconds=1)
        second_offer_id = second_offer.id
        db.commit()
    offers = client.get("/api/v1/waitlist/offers")
    assert offers.status_code == 200
    assert any(item["status"] == "expired" and item["id"] == second_offer_id for item in offers.json())
    with test_session() as db:
        third_offer_record = db.query(WaitlistOffer).filter_by(
            patient_id=scenario["waitlist"][2][1], status="offer_sent"
        ).one()
        third_offer_id = third_offer_record.id

    third_user_id = scenario["waitlist"][2][0]
    set_test_session(client, third_user_id, clinic_id, "patient")
    third_offer = next(
        item for item in client.get("/api/v1/waitlist/offers").json()
        if item["id"] == third_offer_id
    )
    assert third_offer["status"] == "offer_sent"
    with test_session() as db:
        db.get(WaitlistOffer, third_offer["id"]).expires_at = datetime.utcnow() - timedelta(seconds=1)
        db.commit()
    client.get("/api/v1/waitlist/offers")
    with test_session() as db:
        offers = db.query(WaitlistOffer).order_by(WaitlistOffer.id).all()
        assert [item.status for item in offers] == ["rejected", "expired", "expired"]
        entries = db.query(WaitlistEntry).order_by(WaitlistEntry.priority).all()
        assert [item.status for item in entries] == ["waiting", "waiting", "waiting"]

    available = client.get(
        "/api/v1/appointments/availability",
        params={"doctor_id": scenario["doctor_id"], "date": scenario["slot_start"].date().isoformat()},
    )
    slot = next(item for item in available.json()["slots"] if item["start"] == scenario["slot_start"].isoformat())
    assert slot["available"] is True


def test_admin_only_no_show_grace_and_late_rebooking(otp_client, monkeypatch):
    client, test_session, clinic_id, _sent_emails = otp_client
    scenario = seed_cancellation_scenario(test_session, clinic_id, 1)
    settings = get_settings()
    monkeypatch.setattr(settings, "no_show_grace_period_minutes", 15)
    monkeypatch.setattr(settings, "clinic_breaks", "")
    monkeypatch.setattr(
        "app.api.v1.appointments.send_email",
        lambda *_message: None,
    )
    with test_session() as db:
        admin = User(
            clinic_id=clinic_id,
            email="admin@example.com",
            full_name="Clinic Admin",
            password_hash=hash_password("SecureAdminPassword123"),
            role="admin",
        )
        db.add(admin)
        appointment = db.get(Appointment, scenario["appointment_id"])
        appointment.scheduled_start = datetime.now() - timedelta(minutes=5)
        appointment.scheduled_end = datetime.now() + timedelta(minutes=25)
        db.commit()
        admin_id = admin.id

    set_test_session(client, scenario["doctor_id"], clinic_id, "doctor")
    denied = client.post(f"/api/v1/appointments/{scenario['appointment_id']}/no-show")
    assert denied.status_code == 403
    set_test_session(client, admin_id, clinic_id, "admin")
    too_early = client.post(f"/api/v1/appointments/{scenario['appointment_id']}/no-show")
    assert too_early.status_code == 409

    with test_session() as db:
        appointment = db.get(Appointment, scenario["appointment_id"])
        appointment.scheduled_start = datetime.now() - timedelta(minutes=20)
        appointment.scheduled_end = datetime.now() + timedelta(minutes=10)
        db.commit()
    confirmed = client.post(f"/api/v1/appointments/{scenario['appointment_id']}/no-show")
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "no_show"

    available_date = (datetime.now() + timedelta(days=3)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )
    with test_session() as db:
        db.get(User, scenario["doctor_id"]).is_active = False
        db.commit()
    inactive_doctor = client.post(
        f"/api/v1/appointments/{scenario['appointment_id']}/late-rebook",
        json={"scheduled_start": available_date.isoformat(), "patient_confirmed": True},
    )
    assert inactive_doctor.status_code == 404
    with test_session() as db:
        db.get(User, scenario["doctor_id"]).is_active = True
        db.commit()

    blocked_start = available_date
    with test_session() as db:
        db.add(Appointment(
            clinic_id=clinic_id,
            patient_id=scenario["waitlist"][0][1],
            doctor_id=scenario["doctor_id"],
            scheduled_start=blocked_start,
            scheduled_end=blocked_start + timedelta(minutes=30),
            duration_minutes=30,
            status="scheduled",
        ))
        db.commit()
    unavailable = client.post(
        f"/api/v1/appointments/{scenario['appointment_id']}/late-rebook",
        json={"scheduled_start": blocked_start.isoformat(), "patient_confirmed": True},
    )
    assert unavailable.status_code == 409
    not_confirmed = client.post(
        f"/api/v1/appointments/{scenario['appointment_id']}/late-rebook",
        json={
            "scheduled_start": (blocked_start + timedelta(hours=1)).isoformat(),
            "patient_confirmed": False,
        },
    )
    assert not_confirmed.status_code == 400
    booked = client.post(
        f"/api/v1/appointments/{scenario['appointment_id']}/late-rebook",
        json={
            "scheduled_start": (blocked_start + timedelta(hours=1)).isoformat(),
            "patient_confirmed": True,
        },
    )
    assert booked.status_code == 201
    assert booked.json()["status"] == "confirmed"
    assert booked.json()["rescheduled_from_id"] == scenario["appointment_id"]
    with test_session() as db:
        original = db.get(Appointment, scenario["appointment_id"])
        replacement = db.get(Appointment, booked.json()["id"])
        assert original.status == "no_show"
        assert original.no_show_confirmed_by_id == admin_id
        assert replacement.rescheduled_from_id == original.id
        assert db.query(WaitlistOffer).count() == 0
        assert db.query(WaitlistAudit).filter_by(
            appointment_id=original.id, action="no_show_confirmed"
        ).count() == 1


def test_concurrent_bookings_cannot_double_book_doctor_slot(tmp_path, monkeypatch):
    db_file = str(tmp_path / "concurrent-bookings.sqlite").replace("\\", "/")
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 15},
        pool_size=5,
    )
    Base.metadata.create_all(bind=engine)
    test_session = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = test_session()
        try:
            yield db
        finally:
            db.close()

    previous_override = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.api.v1.appointments.send_email", lambda *_message: None)
    try:
        with test_session() as db:
            clinic = Clinic(name="Concurrent", slug="concurrent-test")
            db.add(clinic)
            db.flush()
            doctor = User(
                clinic_id=clinic.id,
                email="concurrent.doctor@example.com",
                full_name="Dr. Concurrent",
                password_hash=hash_password("SecurePassword123"),
                role="doctor",
            )
            patients = [
                User(
                    clinic_id=clinic.id,
                    email=f"concurrent.patient{index}@example.com",
                    full_name=f"Concurrent Patient {index}",
                    password_hash=hash_password("OldPassword123"),
                    role="patient",
                )
                for index in range(2)
            ]
            db.add_all([doctor, *patients])
            db.flush()
            patient_profiles = [Patient(clinic_id=clinic.id, user_id=item.id) for item in patients]
            db.add_all(patient_profiles)
            db.commit()
            clinic_id = clinic.id
            doctor_id = doctor.id
            patient_ids = [item.id for item in patients]

        start = (datetime.now() + timedelta(days=4)).replace(
            hour=9, minute=0, second=0, microsecond=0
        )
        tokens = [
            create_access_token(str(patient_id), clinic_id, "patient", auth_method="email_otp")
            for patient_id in patient_ids
        ]
        client = TestClient(app)

        def book(token):
            return client.post(
                "/api/v1/appointments/",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "patient_id": 0,
                    "doctor_id": doctor_id,
                    "scheduled_start": start.isoformat(),
                    "duration_minutes": 30,
                },
            )

        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(executor.map(book, tokens))
        assert sorted(response.status_code for response in responses) == [201, 409]
        with test_session() as db:
            assert db.query(Appointment).count() == 1
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous_override
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_otp_request_does_not_disclose_whether_an_email_has_an_account(otp_client):
    client, test_session, clinic_id, sent_emails = otp_client
    with test_session() as db:
        db.add(User(
            clinic_id=clinic_id,
            email="patient@example.com",
            full_name="Existing Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        ))
        db.commit()

    existing = client.post(
        "/api/v1/auth/patient/login",
        json={"email": "patient@example.com"},
    )
    unknown = client.post(
        "/api/v1/auth/patient/login",
        json={"email": "unknown@example.com"},
    )
    assert existing.status_code == unknown.status_code == 200
    assert existing.json() == unknown.json()
    assert len(sent_emails) == 1


def test_otp_email_delivery_failure_returns_service_error_and_safe_log(otp_client, monkeypatch, caplog):
    client, test_session, clinic_id, _sent_emails = otp_client
    with test_session() as db:
        db.add(User(
            clinic_id=clinic_id,
            email="patient@example.com",
            full_name="Existing Patient",
            password_hash=hash_password("OldPassword123"),
            role="patient",
        ))
        db.commit()

    def reject_email(*_args):
        raise smtplib.SMTPAuthenticationError(535, b"Authentication failed")

    monkeypatch.setattr("app.api.v1.auth.send_email", reject_email)
    caplog.set_level("ERROR", logger="app.api.v1.auth")

    response = client.post("/api/v1/auth/patient/login", json={"email": "patient@example.com"})

    assert response.status_code == 503
    assert "error_type=SMTPAuthenticationError" in caplog.text
    assert "smtp_code=535" in caplog.text
    assert "patient@example.com" not in caplog.text
