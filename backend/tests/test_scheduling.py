from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import select

from app.models.scheduling import Appointment
from app.models.profiles import DoctorProfile, PatientProfile


def admin_headers(client):
    response = client.post(
        "/auth/login",
        json={"email": "admin@example.com", "password": "test-password"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def next_week_date():
    return date.today() + timedelta(days=7)


def test_active_doctor_directory_is_public_and_minimal(auth_client):
    response = auth_client.get("/doctors")

    assert response.status_code == 200
    assert response.json() == [{
        "id": 1,
        "user_id": 1,
        "full_name": "Test Doctor",
        "specialty": "Cardiology",
        "qualification": None,
        "consultation_fee": "500.00",
    }]


def set_schedule(client, headers, doctor_id, appointment_date):
    return client.put(
        f"/admin/doctors/{doctor_id}/schedules",
        headers=headers,
        json={
            "schedules": [{
                "weekday": appointment_date.weekday(),
                "start_time": "09:00:00",
                "end_time": "10:00:00",
                "slot_minutes": 30,
            }],
        },
    )


def test_admin_sets_weekly_schedule_and_leave_day_has_no_slots(auth_client, test_sessions):
    headers = admin_headers(auth_client)
    with test_sessions() as session:
        doctor_id = session.scalar(select(DoctorProfile.id))
    appointment_date = next_week_date()

    assert auth_client.put(
        f"/admin/doctors/{doctor_id}/schedules",
        json={"schedules": []},
    ).status_code == 401
    schedules = set_schedule(auth_client, headers, doctor_id, appointment_date)
    assert schedules.status_code == 200
    assert len(schedules.json()) == 1

    slots = auth_client.get(
        f"/doctors/{doctor_id}/slots",
        params={"date": appointment_date.isoformat()},
    )
    assert slots.status_code == 200
    assert slots.json()["slots"] == ["09:00", "09:30"]

    leave = auth_client.post(
        f"/admin/doctors/{doctor_id}/leaves",
        headers=headers,
        json={"leave_date": appointment_date.isoformat(), "reason": "Day off"},
    )
    assert leave.status_code == 201
    assert auth_client.get(
        f"/doctors/{doctor_id}/slots",
        params={"date": appointment_date.isoformat()},
    ).json()["slots"] == []

    listed = auth_client.get(f"/admin/doctors/{doctor_id}/leaves", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert auth_client.delete(
        f"/admin/doctors/{doctor_id}/leaves/{leave.json()['id']}",
        headers=headers,
    ).status_code == 204
    assert auth_client.get(
        f"/doctors/{doctor_id}/slots",
        params={"date": appointment_date.isoformat()},
    ).json()["slots"] == ["09:00", "09:30"]


def test_booked_slot_is_hidden_and_cancelled_slot_returns(auth_client, test_sessions):
    headers = admin_headers(auth_client)
    with test_sessions() as session:
        doctor_id = session.scalar(select(DoctorProfile.id))
        patient_id = session.scalar(select(PatientProfile.id))
    appointment_date = next_week_date()
    assert set_schedule(auth_client, headers, doctor_id, appointment_date).status_code == 200

    with test_sessions() as session:
        appointment = Appointment(
            patient_id=patient_id,
            doctor_id=doctor_id,
            appointment_date=appointment_date,
            start_time=time(9, 0),
            status="confirmed",
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        session.add(appointment)
        session.commit()
        appointment_id = appointment.id

    slots = auth_client.get(
        f"/doctors/{doctor_id}/slots",
        params={"date": appointment_date.isoformat()},
    )
    assert slots.status_code == 200
    assert slots.json()["slots"] == ["09:30"]

    with test_sessions() as session:
        appointment = session.get(Appointment, appointment_id)
        appointment.status = "cancelled"
        appointment.cancelled_at = datetime.now(timezone.utc).replace(tzinfo=None)
        session.commit()

    assert auth_client.get(
        f"/doctors/{doctor_id}/slots",
        params={"date": appointment_date.isoformat()},
    ).json()["slots"] == ["09:00", "09:30"]
