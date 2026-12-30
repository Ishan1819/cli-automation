import re
from datetime import date, datetime, time, timedelta

from sqlalchemy import select

from app.models.appointment_notifications import AppointmentFeedback, AppointmentNotification
from app.models.commerce import PrescriptionItem
from app.models.consultation import Consultation
from app.models.scheduling import Appointment
from app.services.appointment_notifications import create_feedback_token


def doctor_headers(client):
    response = client.post(
        "/auth/login",
        json={"email": "doctor@example.com", "password": "test-password"},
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


def add_checked_in_appointment(test_sessions, patient_id=1):
    now = datetime.now()
    with test_sessions() as session:
        appointment = Appointment(
            patient_id=patient_id,
            doctor_id=1,
            appointment_date=date.today() + timedelta(days=1),
            start_time=time(9, 0),
            status="checked_in",
            checked_in_at=now,
            created_at=now,
        )
        session.add(appointment)
        session.commit()
        return appointment.id


def test_doctor_completes_consultation_and_appointment(auth_client, test_sessions):
    doctor = doctor_headers(auth_client)
    appointment_id = add_checked_in_appointment(test_sessions)

    started = auth_client.post(
        f"/appointments/{appointment_id}/consultation/start",
        headers=doctor,
    )
    assert started.status_code == 201
    assert started.json()["ended_at"] is None
    fetched = auth_client.get(
        f"/appointments/{appointment_id}/consultation",
        headers=doctor,
    )
    assert fetched.status_code == 200
    assert fetched.json()["id"] == started.json()["id"]

    completed = auth_client.put(
        f"/appointments/{appointment_id}/consultation",
        headers=doctor,
        json={
            "notes": "Patient reports improvement.",
            "diagnosis": "Seasonal allergy",
            "lab_recommendations": "CBC if symptoms persist",
            "follow_up_date": (date.today() + timedelta(days=14)).isoformat(),
        },
    )
    assert completed.status_code == 200
    assert completed.json()["diagnosis"] == "Seasonal allergy"
    assert completed.json()["follow_up_date"] == (
        date.today() + timedelta(days=14)
    ).isoformat()
    assert completed.json()["ended_at"] is not None

    with test_sessions() as session:
        appointment = session.get(Appointment, appointment_id)
        assert appointment.status == "completed"
        assert session.scalar(
            select(Consultation.id).where(Consultation.appointment_id == appointment_id)
        )
        feedback_notification = session.scalar(
            select(AppointmentNotification).where(
                AppointmentNotification.appointment_id == appointment_id,
                AppointmentNotification.notification_type == "feedback",
            )
        )
        assert feedback_notification.status == "scheduled"

    feedback_token = create_feedback_token(appointment_id)
    feedback = auth_client.post(
        "/feedback",
        json={"token": feedback_token, "rating": 5, "comment": "Great experience"},
    )
    assert feedback.status_code == 201
    with test_sessions() as session:
        saved = session.scalar(
            select(AppointmentFeedback).where(
                AppointmentFeedback.appointment_id == appointment_id
            )
        )
        assert saved.rating == 5
        assert saved.comment == "Great experience"
    assert auth_client.post(
        "/feedback",
        json={"token": feedback_token, "rating": 4},
    ).status_code == 409


def test_history_is_limited_to_ten_newest_and_patient_access_is_scoped(
    auth_client,
    test_sessions,
    caplog,
):
    base = datetime(2026, 1, 1, 9, 0)
    with test_sessions() as session:
        for index in range(12):
            started_at = base + timedelta(days=index)
            appointment = Appointment(
                patient_id=1,
                doctor_id=1,
                appointment_date=started_at.date(),
                start_time=time(9, 0),
                status="completed",
                created_at=started_at,
            )
            session.add(appointment)
            session.flush()
            consultation = Consultation(
                appointment_id=appointment.id,
                patient_id=1,
                doctor_id=1,
                notes=f"Visit note {index}",
                diagnosis=f"diagnosis-{index}",
                started_at=started_at,
                ended_at=started_at + timedelta(minutes=30),
                created_at=started_at,
            )
            session.add(consultation)
            session.flush()
            if index == 11:
                session.add(PrescriptionItem(
                    consultation_id=consultation.id,
                    medicine_name="Example medicine",
                    strength="10 mg",
                    dosage="Once daily",
                    duration_days=5,
                    instructions="After meals",
                    status="dispensed",
                    created_at=started_at,
                ))
        session.commit()

    doctor = doctor_headers(auth_client)
    patient_one = patient_headers(auth_client, caplog, "+919000000001")
    patient_two = patient_headers(auth_client, caplog, "+919000000099")

    history = auth_client.get(
        "/patients/1/history",
        headers=doctor,
    )
    assert history.status_code == 200
    assert len(history.json()) == 10
    assert [item["diagnosis"] for item in history.json()] == [
        f"diagnosis-{index}" for index in range(11, 1, -1)
    ]
    assert history.json()[0]["prescriptions"][0]["medicine_name"] == "Example medicine"
    assert history.json()[0]["prescriptions"][0]["status"] == "dispensed"

    own_history = auth_client.get("/patients/me/history", headers=patient_one)
    assert own_history.status_code == 200
    assert [item["id"] for item in own_history.json()] == [
        item["id"] for item in history.json()
    ]
    assert auth_client.get(
        "/patients/1/history",
        headers=patient_two,
    ).status_code == 403
    assert auth_client.get(
        "/patients/2/history",
        headers=patient_two,
    ).json() == []


def test_doctor_can_search_appointment_patients_by_name(auth_client, test_sessions):
    with test_sessions() as session:
        session.add(Appointment(
            patient_id=1,
            doctor_id=1,
            appointment_date=date.today(),
            start_time=time(10, 0),
            status="scheduled",
            created_at=datetime.now(),
        ))
        session.commit()

    doctor = doctor_headers(auth_client)
    matches = auth_client.get("/patients/", headers=doctor, params={"search": "test pat"})
    missing = auth_client.get("/patients/", headers=doctor, params={"search": "nobody"})

    assert matches.status_code == 200
    assert [patient["full_name"] for patient in matches.json()] == ["Test Patient"]
    assert missing.status_code == 200
    assert missing.json() == []
