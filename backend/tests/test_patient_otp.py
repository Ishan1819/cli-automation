import re
import smtplib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token, hash_password
from app.database.connection import Base, get_db
from app.main import app
from app.models.clinic import Clinic, User
from app.models.clinic_management import Patient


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
    client, _test_session, _clinic_id, _sent_emails = otp_client
    registration = client.post(
        "/api/v1/auth/doctor/register",
        json={
            "clinic": {"name": "Doctor Clinic", "slug": "doctor-clinic"},
            "full_name": "Dr. Example",
            "email": "doctor@example.com",
            "password": "SecurePassword123",
        },
    )
    assert registration.status_code == 201
    assert registration.json()["role"] == "doctor"
    assert client.cookies.get("clinic_access_token")
    assert client.cookies.get("clinic_refresh_token")

    login = client.post(
        "/api/v1/auth/doctor/login",
        json={"email": "doctor@example.com", "password": "SecurePassword123"},
    )
    assert login.status_code == 200
    assert login.json()["role"] == "doctor"
    assert "access_token" not in login.json()
    assert client.post("/api/v1/auth/register", json={}).status_code == 404
    assert client.post("/api/v1/auth/login", json={}).status_code == 404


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
