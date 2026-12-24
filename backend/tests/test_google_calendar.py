from datetime import datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token, hash_password
from app.database.connection import Base, get_db
from app.main import app, apply_additive_schema_migrations
from app.models.clinic import Clinic, User
from app.models.clinic_management import (
    Appointment,
    GoogleCalendarConnection,
    GoogleOAuthState,
    Patient,
    Reminder,
)
from app.services.google_calendar_service import (
    GOOGLE_SCOPES,
    create_oauth_flow,
    credentials_for_connection,
    decrypt_refresh_token,
    encrypt_refresh_token,
)


@pytest.fixture
def calendar_client(monkeypatch):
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

    settings = SimpleNamespace(
        environment="development",
        google_client_id="test-client-id",
        google_client_secret="test-client-secret",
        google_redirect_uri="http://localhost:8001/api/v1/auth/google/callback",
        google_token_encryption_key=Fernet.generate_key().decode("ascii"),
        frontend_url="http://localhost:3000",
        clinic_timezone="Asia/Kolkata",
        clinic_location="",
        reminder_hours_before=24,
        reminder_one_hour_before=1,
    )
    monkeypatch.setattr("app.services.google_calendar_service.get_settings", lambda: settings)
    monkeypatch.setattr("app.api.v1.google_calendar.get_settings", lambda: settings)
    monkeypatch.setattr("app.api.v1.appointments.send_email", lambda *_args: None)
    app.dependency_overrides[get_db] = override_get_db

    with test_session() as db:
        clinic = Clinic(name="Test Clinic", slug="test-clinic", location="123 Clinic Road")
        db.add(clinic)
        db.flush()
        doctor = User(
            clinic_id=clinic.id,
            email="doctor@example.com",
            full_name="Dr. Example",
            password_hash=hash_password("SecurePassword123"),
            role="doctor",
        )
        patient_user = User(
            clinic_id=clinic.id,
            email="patient@example.com",
            full_name="Patient Example",
            password_hash=hash_password("SecurePassword123"),
            role="patient",
        )
        db.add_all([doctor, patient_user])
        db.flush()
        patient = Patient(clinic_id=clinic.id, user_id=patient_user.id)
        db.add(patient)
        db.commit()
        clinic_id = clinic.id
        doctor_id = doctor.id
        patient_id = patient_user.id

    client = TestClient(app)
    client.cookies.set(
        "clinic_access_token",
        create_access_token(str(doctor_id), clinic_id, "doctor"),
        path="/api/v1",
    )
    try:
        yield client, test_session, settings, clinic_id, doctor_id, patient_id
    finally:
        app.dependency_overrides.pop(get_db, None)
        client.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


class FakeFlow:
    def __init__(self, state=None, credentials=None):
        self.state = state
        self.credentials = credentials
        self.fetched_code = None
        self.authorization_options = None

    def authorization_url(self, **kwargs):
        self.authorization_options = kwargs
        return "https://accounts.google.com/o/oauth2/auth?state=" + self.state, self.state

    def fetch_token(self, code):
        self.fetched_code = code


def test_oauth_state_callback_encrypts_refresh_token_and_reports_connected_account(
    calendar_client, monkeypatch
):
    client, test_session, _settings, _clinic_id, _doctor_id, _patient_id = calendar_client
    flow = create_oauth_flow("test-state")
    authorization_url, returned_state = flow.authorization_url(
        state="test-state",
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    authorization_parameters = parse_qs(urlparse(authorization_url).query)
    assert returned_state == "test-state"
    assert authorization_parameters["redirect_uri"] == [
        "http://localhost:8001/api/v1/auth/google/callback"
    ]
    assert set(authorization_parameters["scope"][0].split()) == set(GOOGLE_SCOPES)
    assert authorization_parameters["access_type"] == ["offline"]
    assert authorization_parameters["prompt"] == ["consent"]

    connect_flow = FakeFlow()
    monkeypatch.setattr(
        "app.api.v1.google_calendar.create_oauth_flow",
        lambda state=None: setattr(connect_flow, "state", state) or connect_flow,
    )

    response = client.get("/api/v1/auth/google/connect")

    assert response.status_code == 200
    assert connect_flow.authorization_options["access_type"] == "offline"
    assert connect_flow.authorization_options["prompt"] == "consent"
    assert GOOGLE_SCOPES == [
        "openid",
        "email",
        "https://www.googleapis.com/auth/calendar.events",
    ]
    state = parse_qs(urlparse(response.json()["authorization_url"]).query)["state"][0]
    with test_session() as db:
        saved_state = db.query(GoogleOAuthState).one()
        assert saved_state.state_hash
        assert saved_state.state_hash != state

    credentials = SimpleNamespace(
        id_token="verified-id-token",
        refresh_token="refresh-secret",
        token="access-secret",
        expiry=datetime.utcnow() + timedelta(minutes=45),
    )
    callback_flow = FakeFlow(state=state, credentials=credentials)
    monkeypatch.setattr(
        "app.api.v1.google_calendar.create_oauth_flow",
        lambda _state=None: callback_flow,
    )
    monkeypatch.setattr(
        "app.api.v1.google_calendar.verified_account_email",
        lambda _credentials: "clinic@example.com",
    )

    callback = client.get(
        "/api/v1/auth/google/callback",
        params={"state": state, "code": "authorization-code"},
        follow_redirects=False,
    )

    assert callback.status_code == 303
    assert callback.headers["location"] == "http://localhost:3000/doctor?google_calendar=connected"
    assert callback_flow.fetched_code == "authorization-code"
    with test_session() as db:
        connection = db.query(GoogleCalendarConnection).one()
        assert connection.account_email == "clinic@example.com"
        assert connection.encrypted_refresh_token != "refresh-secret"
        assert decrypt_refresh_token(connection.encrypted_refresh_token) == "refresh-secret"
        assert connection.encrypted_access_token != "access-secret"
        assert decrypt_refresh_token(connection.encrypted_access_token) == "access-secret"
        assert db.query(GoogleOAuthState).count() == 0

    status_response = client.get("/api/v1/auth/google/status")
    assert status_response.status_code == 200
    assert status_response.json()["connected"] is True
    assert status_response.json()["account_email"] == "clinic@example.com"

    replay = client.get(
        "/api/v1/auth/google/callback",
        params={"state": state, "code": "authorization-code"},
        follow_redirects=False,
    )
    assert replay.status_code == 400


def test_patient_cannot_connect_clinic_google_calendar(calendar_client):
    client, _test_session, _settings, clinic_id, _doctor_id, patient_id = calendar_client
    client.cookies.set(
        "clinic_access_token",
        create_access_token(str(patient_id), clinic_id, "patient", auth_method="email_otp"),
        path="/api/v1",
    )

    response = client.get("/api/v1/auth/google/connect")

    assert response.status_code == 403


def test_disconnect_revokes_provider_token_and_removes_local_connection(
    calendar_client, monkeypatch
):
    client, test_session, _settings, clinic_id, doctor_id, _patient_id = calendar_client
    with test_session() as db:
        db.add(GoogleCalendarConnection(
            clinic_id=clinic_id,
            connected_by_user_id=doctor_id,
            account_email="clinic@example.com",
            encrypted_refresh_token=encrypt_refresh_token("refresh-secret"),
            status="connected",
        ))
        db.commit()
    revoke_calls = []

    class RevocationResponse:
        def raise_for_status(self):
            return None

    monkeypatch.setattr(
        "requests.post",
        lambda url, data, timeout: revoke_calls.append((url, data, timeout)) or RevocationResponse(),
    )

    response = client.post("/api/v1/auth/google/disconnect")

    assert response.status_code == 200
    assert response.json() == {
        "status": "disconnected",
        "provider_revocation": "revoked",
    }
    assert revoke_calls[0][1] == {"token": "refresh-secret"}
    with test_session() as db:
        assert db.query(GoogleCalendarConnection).count() == 0


def test_additive_migration_adds_calendar_columns_idempotently():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE clinics (id INTEGER PRIMARY KEY)")
        connection.exec_driver_sql("CREATE TABLE users (id INTEGER PRIMARY KEY)")
        connection.exec_driver_sql("CREATE TABLE appointments (id INTEGER PRIMARY KEY)")
        connection.exec_driver_sql(
            "CREATE TABLE google_calendar_connections (clinic_id INTEGER PRIMARY KEY)"
        )
        connection.exec_driver_sql("INSERT INTO appointments (id) VALUES (1)")
        apply_additive_schema_migrations(connection)
        apply_additive_schema_migrations(connection)
        appointment_columns = {
            column["name"] for column in inspect(connection).get_columns("appointments")
        }
        clinic_columns = {column["name"] for column in inspect(connection).get_columns("clinics")}
        connection_columns = {
            column["name"]
            for column in inspect(connection).get_columns("google_calendar_connections")
        }
        assert {
            "google_event_id",
            "google_sync_status",
            "google_sync_action",
            "google_sync_attempts",
            "google_sync_next_attempt_at",
            "google_sync_last_error",
        }.issubset(appointment_columns)
        assert "location" in clinic_columns
        assert {"encrypted_access_token", "access_token_expires_at"}.issubset(connection_columns)
        assert connection.exec_driver_sql(
            "SELECT google_sync_status, google_sync_attempts FROM appointments WHERE id = 1"
        ).one() == ("not_connected", 0)
    engine.dispose()


def test_calendar_credentials_reuse_valid_access_token_and_refresh_expired_tokens(
    calendar_client, monkeypatch
):
    _client, test_session, _settings, clinic_id, doctor_id, _patient_id = calendar_client
    with test_session() as db:
        connection = GoogleCalendarConnection(
            clinic_id=clinic_id,
            connected_by_user_id=doctor_id,
            account_email="clinic@example.com",
            encrypted_refresh_token=encrypt_refresh_token("refresh-secret"),
            encrypted_access_token=encrypt_refresh_token("old-access"),
            access_token_expires_at=datetime.utcnow() + timedelta(hours=1),
            status="connected",
        )
        db.add(connection)
        db.commit()
        connection = db.get(GoogleCalendarConnection, clinic_id)

        def unexpected_refresh(_credentials, _request):
            raise AssertionError("A valid access token should be reused")

        monkeypatch.setattr(
            "app.services.google_calendar_service.Credentials.refresh",
            unexpected_refresh,
        )
        credentials = credentials_for_connection(db, connection)
        assert credentials.token == "old-access"

        connection.access_token_expires_at = datetime.utcnow() - timedelta(minutes=1)

        def refresh_credentials(credentials, _request):
            credentials.token = "new-access"
            credentials._refresh_token = "rotated-refresh"
            credentials.expiry = datetime.utcnow() + timedelta(hours=1)

        monkeypatch.setattr(
            "app.services.google_calendar_service.Credentials.refresh",
            refresh_credentials,
        )
        credentials = credentials_for_connection(db, connection)
        assert credentials.token == "new-access"
        assert decrypt_refresh_token(connection.encrypted_access_token) == "new-access"
        assert decrypt_refresh_token(connection.encrypted_refresh_token) == "rotated-refresh"


class FakeGoogleRequest:
    def __init__(self, callback):
        self.callback = callback

    def execute(self):
        return self.callback()


class FakeGoogleEvents:
    def __init__(self):
        self.inserted = []
        self.updated = []
        self.deleted = []

    def insert(self, **kwargs):
        self.inserted.append(kwargs)
        return FakeGoogleRequest(lambda: {"id": kwargs["body"]["id"]})

    def update(self, **kwargs):
        self.updated.append(kwargs)
        return FakeGoogleRequest(lambda: {"id": kwargs["eventId"]})

    def delete(self, **kwargs):
        self.deleted.append(kwargs)
        return FakeGoogleRequest(lambda: {})


class FakeGoogleService:
    def __init__(self):
        self.event_api = FakeGoogleEvents()

    def events(self):
        return self.event_api


def test_booking_reschedule_and_cancel_sync_calendar_without_medical_details(
    calendar_client, monkeypatch
):
    client, test_session, _settings, clinic_id, doctor_id, patient_id = calendar_client
    client.cookies.set(
        "clinic_access_token",
        create_access_token(str(patient_id), clinic_id, "patient", auth_method="email_otp"),
        path="/api/v1",
    )
    with test_session() as db:
        db.add(GoogleCalendarConnection(
            clinic_id=clinic_id,
            connected_by_user_id=doctor_id,
            account_email="clinic@example.com",
            encrypted_refresh_token=encrypt_refresh_token("refresh-secret"),
            status="connected",
        ))
        db.commit()

    google = FakeGoogleService()
    monkeypatch.setattr(
        "app.services.google_calendar_service.calendar_service",
        lambda _db, _connection: google,
    )
    appointment_day = (datetime.now() + timedelta(days=3)).date()
    booking = client.post(
        "/api/v1/appointments/",
        json={
            "patient_id": 0,
            "doctor_id": doctor_id,
            "scheduled_start": f"{appointment_day.isoformat()}T09:00:00",
            "duration_minutes": 30,
            "reason": "Sensitive medical reason must not be in Google",
        },
    )

    assert booking.status_code == 201
    assert booking.json()["google_calendar_status"] == "synced"
    assert len(google.event_api.inserted) == 1
    event_request = google.event_api.inserted[0]
    event = event_request["body"]
    assert event_request["sendUpdates"] == "all"
    assert event["attendees"] == [{"email": "patient@example.com"}]
    assert event["location"] == "123 Clinic Road"
    assert "Sensitive medical reason" not in event["description"]
    assert event["start"]["timeZone"] == "Asia/Kolkata"
    appointment_id = booking.json()["id"]
    event_id = event["id"]
    with test_session() as db:
        appointment = db.get(Appointment, appointment_id)
        assert appointment.google_event_id == event_id
        reminders = db.query(Reminder).filter_by(appointment_id=appointment_id).all()
        assert {item.reminder_type for item in reminders} == {
            "appointment_confirmation",
            "appointment_upcoming",
            "appointment_one_hour_before",
        }
    assert len(google.event_api.inserted) == 1

    reschedule_day = (appointment_day + timedelta(days=1)).isoformat()
    rescheduled = client.patch(
        f"/api/v1/appointments/{appointment_id}/reschedule",
        json={"scheduled_start": f"{reschedule_day}T10:00:00", "duration_minutes": 45},
    )
    assert rescheduled.status_code == 200
    assert rescheduled.json()["google_calendar_status"] == "synced"
    assert len(google.event_api.updated) == 1
    assert google.event_api.updated[0]["eventId"] == event_id
    assert google.event_api.updated[0]["sendUpdates"] == "all"
    replacement_id = rescheduled.json()["id"]
    assert replacement_id != appointment_id
    with test_session() as db:
        original = db.get(Appointment, appointment_id)
        replacement = db.get(Appointment, replacement_id)
        assert original.status == "rescheduled"
        assert original.rescheduled_from_id is None
        assert replacement.rescheduled_from_id == appointment_id
        assert replacement.google_event_id == event_id

    cancelled = client.post(f"/api/v1/appointments/{replacement_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["google_calendar_status"] == "synced"
    assert google.event_api.deleted == [{
        "calendarId": "primary",
        "eventId": event_id,
        "sendUpdates": "all",
    }]


def test_google_api_failure_keeps_booking_and_queues_retry(calendar_client, monkeypatch):
    client, test_session, _settings, clinic_id, doctor_id, patient_id = calendar_client
    client.cookies.set(
        "clinic_access_token",
        create_access_token(str(patient_id), clinic_id, "patient", auth_method="email_otp"),
        path="/api/v1",
    )
    with test_session() as db:
        db.add(GoogleCalendarConnection(
            clinic_id=clinic_id,
            connected_by_user_id=doctor_id,
            account_email="clinic@example.com",
            encrypted_refresh_token=encrypt_refresh_token("refresh-secret"),
            status="connected",
        ))
        db.commit()

    def google_is_unavailable(_db, _connection):
        raise OSError("Google is unavailable")

    monkeypatch.setattr(
        "app.services.google_calendar_service.calendar_service",
        google_is_unavailable,
    )
    appointment_day = (datetime.now() + timedelta(days=4)).date()
    response = client.post(
        "/api/v1/appointments/",
        json={
            "patient_id": 0,
            "doctor_id": doctor_id,
            "scheduled_start": f"{appointment_day.isoformat()}T09:00:00",
            "duration_minutes": 30,
        },
    )

    assert response.status_code == 201
    assert response.json()["google_calendar_status"] == "retrying"
    with test_session() as db:
        appointment = db.get(Appointment, response.json()["id"])
        assert appointment.status == "scheduled"
        assert appointment.google_sync_status == "retrying"
        assert appointment.google_sync_next_attempt_at is not None
