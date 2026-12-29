import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core.permissions import require_role
from app.database.connection import get_db
from app.main import app
from app.models.profiles import DoctorProfile, PatientProfile, StaffProfile
from app.models.user import User
from app.models.otp_code import OtpCode
from app.api.v1 import auth as auth_api
from app.services import patient_otp
from sqlalchemy import select


@pytest.mark.parametrize("role", ["doctor", "admin", "pharmacist"])
def test_staff_login_issues_redis_backed_tokens(auth_client, role):
    response = auth_client.post(
        "/auth/login",
        json={"email": f"{role}@example.com", "password": "test-password"},
    )

    assert response.status_code == 200
    tokens = response.json()
    assert tokens["role"] == role
    assert tokens["access_token"]
    assert tokens["refresh_token"]

    current_user = auth_client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert current_user.status_code == 200
    assert current_user.json()["role"] == role


def test_protected_route_returns_401_without_token_and_403_for_wrong_role(auth_client):
    def admin_only(user: User = Depends(require_role("admin"))):
        return {"role": user.role}

    protected_app = FastAPI()
    protected_app.add_api_route("/protected/admin", admin_only)
    protected_app.dependency_overrides[get_db] = app.dependency_overrides[get_db]

    with TestClient(protected_app) as protected_client:
        assert protected_client.get("/protected/admin").status_code == 401

        doctor_tokens = auth_client.post(
            "/auth/login",
            json={"email": "doctor@example.com", "password": "test-password"},
        ).json()
        forbidden = protected_client.get(
            "/protected/admin",
            headers={"Authorization": f"Bearer {doctor_tokens['access_token']}"},
        )
        assert forbidden.status_code == 403


def test_patient_otp_is_single_use_and_issues_tokens(auth_client, caplog, monkeypatch):
    settings = SimpleNamespace(
        secret_key="test-secret",
        environment="development",
        phone_default_country_code="+91",
    )
    monkeypatch.setattr(
        auth_api,
        "get_settings",
        lambda: settings,
    )
    monkeypatch.setattr(patient_otp, "get_settings", lambda: settings)
    caplog.set_level("INFO", logger="app.api.v1.auth")
    phone = "+919000000001"

    sent = auth_client.post("/auth/send-otp", json={"phone": phone})
    assert sent.status_code == 200
    match = re.search(r"OTP for \S+: (\d{6})", caplog.text)
    assert match

    verified = auth_client.post(
        "/auth/verify-otp",
        json={"phone": phone, "code": match.group(1)},
    )
    assert verified.status_code == 200
    tokens = verified.json()
    assert tokens["role"] == "patient"
    assert auth_client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    ).json()["role"] == "patient"

    reused = auth_client.post(
        "/auth/verify-otp",
        json={"phone": phone, "code": match.group(1)},
    )
    assert reused.status_code == 401


def test_patient_otp_verification_accepts_aware_database_expiry(monkeypatch):
    settings = SimpleNamespace(
        secret_key="test-secret",
        phone_default_country_code="+91",
    )
    monkeypatch.setattr(patient_otp, "get_settings", lambda: settings)
    phone = "+919421329910"
    user = SimpleNamespace(id=7, role="patient", is_active=True, last_login_at=None)
    otp = SimpleNamespace(
        code_hash=patient_otp._otp_digest(phone, "123456"),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        attempts=0,
        used_at=None,
    )

    class FakeSession:
        def __init__(self):
            self.scalar_calls = 0

        def scalar(self, _statement):
            self.scalar_calls += 1
            return user if self.scalar_calls == 1 else otp

        def commit(self):
            pass

    verified = patient_otp.verify_patient_otp(FakeSession(), phone, "123456")

    assert verified is user
    assert otp.used_at is not None


def test_patient_signup_creates_user_and_profile(auth_client, test_sessions):
    response = auth_client.post(
        "/auth/patient/signup",
        json={
            "full_name": "New Patient",
            "phone": "+919000000010",
            "date_of_birth": "1994-06-15",
            "gender": "female",
            "blood_group": "O+",
        },
    )

    assert response.status_code == 201
    with test_sessions() as session:
        user = session.scalar(select(User).where(User.phone == "+919000000010"))
        profile = session.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
        assert user.role == "patient"
        assert user.full_name == "New Patient"
        assert profile.date_of_birth == date(1994, 6, 15)
        assert profile.gender == "female"
        assert profile.blood_group == "O+"


def test_doctor_signup_maps_start_year_to_experience(auth_client, test_sessions):
    start_year = date.today().year - 7
    response = auth_client.post(
        "/auth/doctor/signup",
        json={
            "full_name": "New Doctor",
            "email": "newdoctor@example.com",
            "password": "secure-password",
            "specialty": "Cardiology",
            "qualification": "MD",
            "experience_start_year": start_year,
            "consultation_fee": "750.00",
            "room_no": "12",
        },
    )

    assert response.status_code == 201
    login_response = auth_client.post(
        "/auth/login",
        json={"email": "newdoctor@example.com", "password": "secure-password"},
    )
    assert login_response.status_code == 401
    with test_sessions() as session:
        user = session.scalar(select(User).where(User.email == "newdoctor@example.com"))
        profile = session.scalar(select(DoctorProfile).where(DoctorProfile.user_id == user.id))
        assert user.role == "doctor"
        assert not user.is_active
        assert profile.specialty == "Cardiology"
        assert profile.experience_years == 7
        assert profile.consultation_fee == Decimal("750.00")
        assert profile.room_no == "12"
        assert not profile.is_active


def test_pharmacist_signup_creates_staff_profile(auth_client, test_sessions):
    response = auth_client.post(
        "/auth/pharmacist/signup",
        json={
            "full_name": "New Pharmacist",
            "email": "newpharmacist@example.com",
            "password": "secure-password",
            "phone": "+919000000011",
            "joined_on": "2026-01-02",
        },
    )

    assert response.status_code == 201
    login_response = auth_client.post(
        "/auth/login",
        json={"email": "newpharmacist@example.com", "password": "secure-password"},
    )
    assert login_response.status_code == 401
    with test_sessions() as session:
        user = session.scalar(select(User).where(User.email == "newpharmacist@example.com"))
        profile = session.scalar(select(StaffProfile).where(StaffProfile.user_id == user.id))
        assert user.role == "pharmacist"
        assert not user.is_active
        assert profile.staff_role == "pharmacist"
        assert profile.joined_on == date(2026, 1, 2)
        assert not profile.is_active


def test_patient_otp_does_not_claim_delivery_outside_development(
    auth_client,
    test_sessions,
    monkeypatch,
):
    monkeypatch.setattr(
        auth_api,
        "get_settings",
        lambda: SimpleNamespace(environment="production"),
    )
    response = auth_client.post(
        "/auth/send-otp",
        json={"phone": "+919000000001"},
    )

    assert response.status_code == 503
    with test_sessions() as session:
        assert session.scalar(select(OtpCode.id)) is None


def test_refresh_rotates_tokens_and_revokes_old_access(auth_client):
    tokens = auth_client.post(
        "/auth/login",
        json={"email": "doctor@example.com", "password": "test-password"},
    ).json()

    refreshed = auth_client.post(
        "/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert refreshed.status_code == 200
    rotated = refreshed.json()
    assert rotated["refresh_token"] != tokens["refresh_token"]
    assert auth_client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    ).status_code == 401
    assert auth_client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {rotated['access_token']}"},
    ).status_code == 200
    assert auth_client.post(
        "/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    ).status_code == 401


def test_invalid_staff_credentials_are_rejected(auth_client):
    response = auth_client.post(
        "/auth/login",
        json={"email": "doctor@example.com", "password": "wrong-password"},
    )

    assert response.status_code == 401
