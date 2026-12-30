import re
from datetime import date, datetime, time, timedelta

from sqlalchemy import select

from app.models.appointment_notifications import AppointmentNotification
from app.models.scheduling import Appointment


def admin_headers(client):
    response = client.post(
        "/auth/login",
        json={"email": "admin@example.com", "password": "test-password"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def patient_headers(client, caplog, phone="+919000000001"):
    caplog.set_level("INFO", logger="app.api.v1.auth")
    caplog.clear()
    sent = client.post("/auth/send-otp", json={"phone": phone})
    assert sent.status_code == 200
    match = re.search(r"OTP for \S+: (\d{6})", caplog.text)
    assert match
    verified = client.post(
        "/auth/verify-otp",
        json={"phone": phone, "code": match.group(1)},
    )
    assert verified.status_code == 200
    return {"Authorization": f"Bearer {verified.json()['access_token']}"}


def schedule_day(client, headers, doctor_id, day, start="09:00:00", end="11:00:00"):
    response = client.put(
        f"/admin/doctors/{doctor_id}/schedules",
        headers=headers,
        json={
            "schedules": [{
                "weekday": day.weekday(),
                "start_time": start,
                "end_time": end,
                "slot_minutes": 30,
            }],
        },
    )
    assert response.status_code == 200


def book(client, headers, doctor_id, day, start_time):
    response = client.post(
        "/appointments",
        headers=headers,
        json={
            "doctor_id": doctor_id,
            "appointment_date": day.isoformat(),
            "start_time": start_time,
        },
    )
    assert response.status_code == 201
    return response.json()


def test_patient_can_reschedule_upcoming_appointment(auth_client, test_sessions, caplog):
    admin = admin_headers(auth_client)
    target = date.today() + timedelta(days=2)
    schedule_day(auth_client, admin, 1, target)

    patient = patient_headers(auth_client, caplog)
    booked = book(auth_client, patient, 1, target, "09:00:00")

    rescheduled = auth_client.post(
        f"/appointments/{booked['id']}/reschedule",
        headers=patient,
        json={"appointment_date": target.isoformat(), "start_time": "10:00:00"},
    )
    assert rescheduled.status_code == 200, rescheduled.json()
    assert time.fromisoformat(rescheduled.json()["start_time"]) == time(10, 0)
    assert rescheduled.json()["appointment_date"] == target.isoformat()

    slots = auth_client.get(
        "/doctors/1/slots",
        params={"date": target.isoformat()},
        headers=patient,
    ).json()["slots"]
    assert "09:00" in slots
    assert "10:00" not in slots

    with test_sessions() as session:
        reminders = session.scalars(
            select(AppointmentNotification).where(
                AppointmentNotification.appointment_id == booked["id"],
                AppointmentNotification.notification_type == "reminder_3h",
            )
        ).all()
        assert any(item.status == "scheduled" for item in reminders)


def test_reschedule_is_rejected_less_than_one_hour_before(auth_client, test_sessions, caplog):
    patient = patient_headers(auth_client, caplog)
    soon = datetime.now() + timedelta(minutes=30)
    with test_sessions() as session:
        session.add(Appointment(
            patient_id=1,
            doctor_id=1,
            appointment_date=soon.date(),
            start_time=soon.time(),
            status="confirmed",
            created_at=datetime.now(),
        ))
        session.commit()
        appointment_id = session.scalar(select(Appointment.id))

    response = auth_client.post(
        f"/appointments/{appointment_id}/reschedule",
        headers=patient,
        json={"appointment_date": (date.today() + timedelta(days=1)).isoformat(), "start_time": "09:00:00"},
    )
    assert response.status_code == 409
    assert "1 hour" in response.json()["detail"]


def test_reschedule_rejects_a_taken_slot(auth_client, test_sessions, caplog):
    admin = admin_headers(auth_client)
    target = date.today() + timedelta(days=3)
    schedule_day(auth_client, admin, 1, target)

    patient_one = patient_headers(auth_client, caplog, "+919000000001")
    patient_two = patient_headers(auth_client, caplog, "+919000000099")
    first = book(auth_client, patient_one, 1, target, "09:00:00")
    book(auth_client, patient_two, 1, target, "10:00:00")

    response = auth_client.post(
        f"/appointments/{first['id']}/reschedule",
        headers=patient_one,
        json={"appointment_date": target.isoformat(), "start_time": "10:00:00"},
    )
    assert response.status_code == 409
    assert "no longer available" in response.json()["detail"]


def test_reschedule_is_scoped_to_the_own_appointments(auth_client, test_sessions, caplog):
    patient_two = patient_headers(auth_client, caplog, "+919000000099")
    target = date.today() + timedelta(days=3)
    with test_sessions() as session:
        session.add(Appointment(
            patient_id=1,
            doctor_id=1,
            appointment_date=target,
            start_time=time(9, 0),
            status="confirmed",
            created_at=datetime.now(),
        ))
        session.commit()
        appointment_id = session.scalar(select(Appointment.id))

    response = auth_client.post(
        f"/appointments/{appointment_id}/reschedule",
        headers=patient_two,
        json={"appointment_date": target.isoformat(), "start_time": "10:00:00"},
    )
    assert response.status_code == 404