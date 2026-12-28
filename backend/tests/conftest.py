from datetime import datetime, time, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import hash_password
from app.database.connection import Base, get_db
from app.main import app
from app.models.profiles import ClinicSettings, DoctorProfile, PatientProfile
from app.models.user import User
from app.core import token_store


class FakePipeline:
    def __init__(self, client):
        self.client = client
        self.operations = []

    def set(self, key, value, ex=None):
        self.operations.append((key, value, ex))
        return self

    def execute(self):
        return [self.client.set(key, value, ex=ttl) for key, value, ttl in self.operations]


class FakeRedis:
    def __init__(self):
        self.values = {}

    def pipeline(self, transaction=True):
        return FakePipeline(self)

    def set(self, key, value, ex=None):
        self.values[key] = value
        return True

    def exists(self, key):
        return int(key in self.values)

    def getdel(self, key):
        return self.values.pop(key, None)

    def delete(self, key):
        return int(self.values.pop(key, None) is not None)


@pytest.fixture
def test_sessions():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(test_engine)
    test_sessions = sessionmaker(bind=test_engine, autocommit=False, autoflush=False)
    with test_sessions() as session:
        for index, role in enumerate(
            ("doctor", "admin", "pharmacist", "patient", "patient", "patient"),
            start=1,
        ):
            session.add(User(
                id=index,
                role=role,
                full_name=f"Test {role.title()}",
                email=f"{role}@example.com" if role != "patient" else None,
                phone={
                    4: "+919000000001",
                    5: "+919000000099",
                    6: "+919000000098",
                }.get(index),
                password_hash=hash_password("test-password") if role != "patient" else None,
                is_active=True,
                created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            ))
        session.add(DoctorProfile(
            id=1,
            user_id=1,
            specialty="Cardiology",
            consultation_fee=Decimal("500.00"),
            is_active=True,
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        ))
        session.add_all([
            PatientProfile(id=1, user_id=4, created_at=datetime.now(timezone.utc).replace(tzinfo=None)),
            PatientProfile(id=2, user_id=5, created_at=datetime.now(timezone.utc).replace(tzinfo=None)),
            PatientProfile(id=3, user_id=6, created_at=datetime.now(timezone.utc).replace(tzinfo=None)),
        ])
        session.add(ClinicSettings(
            id=1,
            clinic_name="Test Clinic",
            opening_time=time(9, 0),
            closing_time=time(18, 0),
            default_slot_minutes=15,
            reminders_enabled=True,
            walkin_enabled=False,
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        ))
        session.commit()

    yield test_sessions
    test_engine.dispose()


@pytest.fixture
def auth_client(monkeypatch, test_sessions):
    def override_get_db():
        with test_sessions() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    fake_redis = FakeRedis()
    monkeypatch.setattr(token_store, "get_redis_client", lambda: fake_redis)

    with TestClient(app) as client:
        yield client

    app.dependency_overrides.clear()
