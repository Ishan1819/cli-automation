import re
from datetime import date, datetime, time, timedelta

from sqlalchemy import select

from app.models.consultation import Consultation
from app.models.appointment_notifications import AppointmentNotification
from app.models.profiles import DoctorProfile
from app.models.scheduling import Appointment, WaitlistEntry


def admin_headers(client):
    response = client.post(
        "/auth/login",
        json={"email": "admin@example.com", "password": "test-password"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def patient_headers(client, caplog, phone):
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


def schedule_two_slots(client, headers, doctor_id):
    appointment_date = date.today() + timedelta(days=7)
    response = client.put(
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
    assert response.status_code == 200
    return appointment_date


def doctor_id_from_db(test_sessions):
    with test_sessions() as session:
        return session.scalar(select(DoctorProfile.id))


def test_patient_booking_rejects_double_booking_and_can_cancel(auth_client, test_sessions, caplog):
    admin = admin_headers(auth_client)
    doctor_id = doctor_id_from_db(test_sessions)
    appointment_date = schedule_two_slots(auth_client, admin, doctor_id)
    patient_one = patient_headers(auth_client, caplog, "+919000000001")
    patient_two = patient_headers(auth_client, caplog, "+919000000099")
    payload = {
        "doctor_id": doctor_id,
        "appointment_date": appointment_date.isoformat(),
        "start_time": "09:00:00",
    }

    booked = auth_client.post("/appointments", headers=patient_one, json=payload)
    assert booked.status_code == 201
    with test_sessions() as session:
        notifications = session.scalars(
            select(AppointmentNotification).where(
                AppointmentNotification.appointment_id == booked.json()["id"]
            )
        ).all()
        assert {item.notification_type for item in notifications} == {
            "booking_confirmation",
            "reminder_3h",
            "reminder_30m",
        }
    assert auth_client.post("/appointments", headers=patient_two, json=payload).status_code == 409
    assert auth_client.get(
        f"/doctors/{doctor_id}/slots",
        params={"date": appointment_date.isoformat()},
    ).json()["slots"] == ["09:30"]

    cancelled = auth_client.delete(
        f"/appointments/{booked.json()['id']}",
        headers=patient_one,
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    with test_sessions() as session:
        statuses = session.scalars(
            select(AppointmentNotification.status).where(
                AppointmentNotification.appointment_id == booked.json()["id"]
            )
        ).all()
        assert statuses == ["cancelled", "cancelled", "cancelled"]
    assert auth_client.get(
        f"/doctors/{doctor_id}/slots",
        params={"date": appointment_date.isoformat()},
    ).json()["slots"] == ["09:00", "09:30"]


def test_doctor_opening_hours_provide_15_minute_slots_for_booking(
    auth_client,
    test_sessions,
    caplog,
):
    admin = admin_headers(auth_client)
    doctor_id = doctor_id_from_db(test_sessions)
    appointment_date = schedule_two_slots(auth_client, admin, doctor_id)
    with test_sessions() as session:
        doctor = session.get(DoctorProfile, doctor_id)
        doctor.opening_hours = "9:00 AM - 6:00 PM"
        session.commit()

    slots = auth_client.get(
        f"/doctors/{doctor_id}/slots",
        params={"date": appointment_date.isoformat()},
    ).json()["slots"]
    assert "12:30" in slots
    assert "17:45" in slots
    assert "18:00" not in slots
    assert len(slots) == 36

    patient_one = patient_headers(auth_client, caplog, "+919000000001")
    patient_two = patient_headers(auth_client, caplog, "+919000000099")
    payload = {
        "doctor_id": doctor_id,
        "appointment_date": appointment_date.isoformat(),
        "start_time": "12:30:00",
    }
    booked = auth_client.post("/appointments", headers=patient_one, json=payload)
    assert booked.status_code == 201
    assert auth_client.post("/appointments", headers=patient_two, json=payload).status_code == 409


def test_booking_rejects_timezone_aware_start_time_with_validation_error(auth_client, caplog):
    patient = patient_headers(auth_client, caplog, "+919000000001")
    response = auth_client.post(
        "/appointments",
        headers=patient,
        json={
            "doctor_id": 1,
            "appointment_date": (date.today() + timedelta(days=1)).isoformat(),
            "start_time": "09:00:00+05:30",
        },
    )

    assert response.status_code == 422
    assert "local time without a timezone offset" in response.json()["detail"][0]["msg"]


def test_doctor_appointments_include_patient_name_reason_and_returning_status(
    auth_client,
    test_sessions,
    caplog,
):
    admin = admin_headers(auth_client)
    doctor_response = auth_client.post(
        "/auth/login",
        json={"email": "doctor@example.com", "password": "test-password"},
    )
    doctor_headers = {"Authorization": f"Bearer {doctor_response.json()['access_token']}"}
    appointment_date = date.today() + timedelta(days=7)
    schedule_two_slots(auth_client, admin, 1)

    with test_sessions() as session:
        old_appointment = Appointment(
            patient_id=2,
            doctor_id=1,
            appointment_date=date.today() - timedelta(days=10),
            start_time=time(9, 0),
            status="completed",
            created_at=datetime.now(),
        )
        session.add(old_appointment)
        session.flush()
        prior_visit = datetime.now() - timedelta(days=10)
        session.add(Consultation(
            appointment_id=old_appointment.id,
            patient_id=2,
            doctor_id=1,
            diagnosis="Earlier visit",
            started_at=prior_visit,
            ended_at=prior_visit,
            created_at=prior_visit,
        ))
        session.commit()

    new_patient = patient_headers(auth_client, caplog, "+919000000001")
    returning_patient = patient_headers(auth_client, caplog, "+919000000099")
    for headers, start_time, reason in (
        (new_patient, "09:00:00", "Fever"),
        (returning_patient, "09:30:00", "Follow-up"),
    ):
        response = auth_client.post(
            "/appointments",
            headers=headers,
            json={
                "doctor_id": 1,
                "appointment_date": appointment_date.isoformat(),
                "start_time": start_time,
                "reason": reason,
            },
        )
        assert response.status_code == 201

    response = auth_client.get(
        "/appointments",
        headers=doctor_headers,
        params={"scope": "upcoming"},
    )
    assert response.status_code == 200
    appointments = response.json()
    assert [(item["patient_id"], item["is_new_patient"], item["reason"]) for item in appointments] == [
        (1, True, "Fever"),
        (2, False, "Follow-up"),
    ]
    assert all(item["patient_name"] for item in appointments)


def test_check_in_assigns_tokens_and_queue_uses_token_order(
    auth_client,
    test_sessions,
    caplog,
):
    admin = admin_headers(auth_client)
    doctor_id = doctor_id_from_db(test_sessions)
    appointment_date = schedule_two_slots(auth_client, admin, doctor_id)
    patient = patient_headers(auth_client, caplog, "+919000000001")
    doctor = auth_client.post(
        "/auth/login",
        json={"email": "doctor@example.com", "password": "test-password"},
    ).json()
    doctor_headers = {"Authorization": f"Bearer {doctor['access_token']}"}

    appointments = []
    for start_time in ("09:00:00", "09:30:00"):
        response = auth_client.post(
            "/appointments",
            headers=patient,
            json={
                "doctor_id": doctor_id,
                "appointment_date": appointment_date.isoformat(),
                "start_time": start_time,
            },
        )
        assert response.status_code == 201
        appointments.append(response.json())

    checked_in_later_slot = auth_client.post(
        f"/admin/appointments/{appointments[1]['id']}/check-in",
        headers=admin,
    )
    checked_in_earlier_slot = auth_client.post(
        f"/admin/appointments/{appointments[0]['id']}/check-in",
        headers=admin,
    )
    assert checked_in_later_slot.json()["token_no"] == 1
    assert checked_in_earlier_slot.json()["token_no"] == 2
    assert auth_client.post(
        f"/admin/appointments/{appointments[1]['id']}/check-in",
        headers=admin,
    ).json()["token_no"] == 1

    queue = auth_client.get(
        f"/doctors/{doctor_id}/queue",
        headers=doctor_headers,
        params={"date": appointment_date.isoformat()},
    )
    assert queue.status_code == 200
    assert [entry["appointment_id"] for entry in queue.json()] == [
        appointments[1]["id"],
        appointments[0]["id"],
    ]
    assert [entry["token_no"] for entry in queue.json()] == [1, 2]

    upcoming = auth_client.get(
        "/appointments",
        headers=doctor_headers,
        params={"scope": "upcoming"},
    )
    assert upcoming.status_code == 200
    assert len(upcoming.json()) == 2


def test_cancelled_slot_notifies_first_waitlist_patient_and_accepts(
    auth_client,
    test_sessions,
    caplog,
):
    admin = admin_headers(auth_client)
    doctor_id = doctor_id_from_db(test_sessions)
    appointment_date = schedule_two_slots(auth_client, admin, doctor_id)
    first_patient = patient_headers(auth_client, caplog, "+919000000001")
    waiting_patient = patient_headers(auth_client, caplog, "+919000000099")
    next_waiting_patient = patient_headers(auth_client, caplog, "+919000000098")

    booked = auth_client.post(
        "/appointments",
        headers=first_patient,
        json={
            "doctor_id": doctor_id,
            "appointment_date": appointment_date.isoformat(),
            "start_time": "09:00:00",
        },
    )
    assert booked.status_code == 201
    joined = auth_client.post(
        "/waitlist",
        headers=waiting_patient,
        json={
            "doctor_id": doctor_id,
            "preferred_date": appointment_date.isoformat(),
        },
    )
    assert joined.status_code == 201
    assert joined.json()["queue_position"] == 1
    next_joined = auth_client.post(
        "/waitlist",
        headers=next_waiting_patient,
        json={
            "doctor_id": doctor_id,
            "preferred_date": appointment_date.isoformat(),
        },
    )
    assert next_joined.status_code == 201
    assert next_joined.json()["queue_position"] == 2

    cancelled = auth_client.delete(
        f"/appointments/{booked.json()['id']}",
        headers=first_patient,
    )
    assert cancelled.status_code == 200
    mine = auth_client.get("/waitlist", headers=waiting_patient)
    assert mine.status_code == 200
    entry = mine.json()[0]
    assert entry["status"] == "notified"
    assert entry["notified_at"] is not None
    next_entry = auth_client.get("/waitlist", headers=next_waiting_patient).json()[0]
    assert next_entry["status"] == "waiting"
    assert auth_client.get(
        f"/doctors/{doctor_id}/slots",
        params={"date": appointment_date.isoformat()},
    ).json()["slots"] == ["09:00", "09:30"]

    with test_sessions() as session:
        notified = session.get(WaitlistEntry, entry["id"])
        assert notified.status == "notified"
        assert notified.notified_at is not None
