import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.models.commerce import Invoice, Payment, PrescriptionItem
from app.models.consultation import Consultation
from app.models.scheduling import Appointment


def staff_headers(client, role):
    response = client.post(
        "/auth/login",
        json={"email": f"{role}@example.com", "password": "test-password"},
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


def add_checked_in_appointment(test_sessions):
    now = datetime.now()
    with test_sessions() as session:
        appointment = Appointment(
            patient_id=1,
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


def complete_consultation(client, test_sessions, doctor_headers):
    appointment_id = add_checked_in_appointment(test_sessions)
    started = client.post(
        f"/appointments/{appointment_id}/consultation/start",
        headers=doctor_headers,
    )
    assert started.status_code == 201
    completed = client.put(
        f"/appointments/{appointment_id}/consultation",
        headers=doctor_headers,
        json={"diagnosis": "Routine follow-up"},
    )
    assert completed.status_code == 200
    return completed.json()["id"]


def test_prescription_is_dispensed_and_patient_sees_updated_status(
    auth_client,
    test_sessions,
    caplog,
):
    doctor = staff_headers(auth_client, "doctor")
    pharmacist = staff_headers(auth_client, "pharmacist")
    patient = patient_headers(auth_client, caplog)
    consultation_id = complete_consultation(auth_client, test_sessions, doctor)

    issued = auth_client.post(
        f"/consultations/{consultation_id}/prescriptions",
        headers=doctor,
        json={
            "items": [
                {
                    "medicine_name": "Amoxicillin",
                    "strength": "500 mg",
                    "dosage": "One capsule twice daily",
                    "duration_days": 5,
                    "instructions": "Take after meals",
                },
                {
                    "medicine_name": "Cetirizine",
                    "strength": "10 mg",
                    "dosage": "One tablet daily",
                },
            ],
        },
    )
    assert issued.status_code == 201
    first_item_id = issued.json()[0]["prescription_id"]

    queue = auth_client.get("/pharmacy/queue", headers=pharmacist)
    assert queue.status_code == 200
    assert len(queue.json()) == 1
    group = queue.json()[0]
    assert group["consultation_id"] == consultation_id
    assert group["patient_name"] == "Test Patient"
    assert len(group["medicines"]) == 2
    assert {item["status"] for item in group["medicines"]} == {"pending"}
    searched = auth_client.get(
        "/pharmacy/queue",
        headers=pharmacist,
        params={"search": "Amoxicillin"},
    )
    assert searched.status_code == 200
    assert len(searched.json()[0]["medicines"]) == 1

    preparing = auth_client.patch(
        f"/pharmacy/prescriptions/{first_item_id}/status",
        headers=pharmacist,
        json={"status": "preparing"},
    )
    assert preparing.status_code == 200
    patient_queue = auth_client.get(
        "/patients/me/prescriptions",
        headers=patient,
    )
    assert patient_queue.json()[0]["medicines"][0]["status"] == "preparing"
    dispensed = auth_client.patch(
        f"/pharmacy/prescriptions/{first_item_id}/status",
        headers=pharmacist,
        json={"status": "dispensed"},
    )
    assert dispensed.status_code == 200
    assert dispensed.json()["dispensed_by"] == 3

    patient_prescriptions = auth_client.get(
        "/patients/me/prescriptions",
        headers=patient,
    )
    assert patient_prescriptions.status_code == 200
    medicines = patient_prescriptions.json()[0]["medicines"]
    assert [item["status"] for item in medicines] == ["dispensed", "pending"]

    history = auth_client.get("/pharmacy/history", headers=pharmacist)
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["medicines"][0]["status"] == "dispensed"
    analytics = auth_client.get(
        "/pharmacy/analytics",
        headers=pharmacist,
        params={"days": 30},
    )
    assert analytics.status_code == 200
    pharmacy_stats = analytics.json()
    assert pharmacy_stats["pending"] == 1
    assert pharmacy_stats["preparing"] == 0
    assert pharmacy_stats["dispensed"] == 1
    assert pharmacy_stats["top_medicines"] == [{"medicine_name": "Amoxicillin", "count": 1}]
    assert pharmacy_stats["prescriptions_per_week"][-1]["created"] == 2
    assert pharmacy_stats["prescriptions_per_week"][-1]["dispensed"] == 1
    assert any(
        item["type"] == "prescription"
        for item in auth_client.get("/notifications", headers=patient).json()
    )

    with test_sessions() as session:
        assert session.get(PrescriptionItem, first_item_id).status == "dispensed"


def test_booking_notifications_invoice_payment_and_admin_stats(
    auth_client,
    test_sessions,
    caplog,
):
    admin = staff_headers(auth_client, "admin")
    doctor = staff_headers(auth_client, "doctor")
    patient = patient_headers(auth_client, caplog)
    appointment_date = date.today() + timedelta(days=1)
    schedule = auth_client.put(
        "/admin/doctors/1/schedules",
        headers=admin,
        json={
            "schedules": [{
                "weekday": appointment_date.weekday(),
                "start_time": "09:00:00",
                "end_time": "09:30:00",
                "slot_minutes": 30,
            }],
        },
    )
    assert schedule.status_code == 200

    booked = auth_client.post(
        "/appointments",
        headers=patient,
        json={
            "doctor_id": 1,
            "appointment_date": appointment_date.isoformat(),
            "start_time": "09:00:00",
        },
    )
    assert booked.status_code == 201
    patient_notices = auth_client.get("/notifications", headers=patient).json()
    doctor_notices = auth_client.get("/notifications", headers=doctor).json()
    assert any(item["type"] == "appointment" for item in patient_notices)
    assert any(item["type"] == "appointment" for item in doctor_notices)

    checked_in = auth_client.post(
        f"/admin/appointments/{booked.json()['id']}/check-in",
        headers=admin,
    )
    assert checked_in.status_code == 200
    started = auth_client.post(
        f"/appointments/{booked.json()['id']}/consultation/start",
        headers=doctor,
    )
    assert started.status_code == 201
    completed = auth_client.put(
        f"/appointments/{booked.json()['id']}/consultation",
        headers=doctor,
        json={"diagnosis": "Routine visit"},
    )
    assert completed.status_code == 200

    invoices = auth_client.get("/invoices", headers=patient)
    assert invoices.status_code == 200
    assert len(invoices.json()) == 1
    invoice = invoices.json()[0]
    assert invoice["status"] == "due"
    assert Decimal(invoice["total_amount"]) == Decimal("500.00")
    assert invoice["items"][0]["description"] == "Consultation"
    assert any(
        item["type"] == "billing"
        for item in auth_client.get("/notifications", headers=patient).json()
    )

    payment = auth_client.post(
        f"/invoices/{invoice['id']}/pay",
        headers=patient,
        json={"method": "upi"},
    )
    assert payment.status_code == 201
    assert Decimal(payment.json()["amount"]) == Decimal("500.00")
    assert auth_client.get("/invoices", headers=patient).json()[0]["status"] == "paid"
    assert auth_client.post(
        f"/invoices/{invoice['id']}/pay",
        headers=patient,
        json={"method": "upi"},
    ).status_code == 409

    admin_stats = auth_client.get("/admin/analytics", headers=admin)
    assert admin_stats.status_code == 200
    stats = admin_stats.json()
    current_week = date.today() - timedelta(days=date.today().weekday())
    visits_this_week = next(
        item["count"]
        for item in stats["visits_per_week"]
        if item["week_start"] == current_week.isoformat()
    )
    assert visits_this_week == 1
    assert Decimal(stats["revenue"]) == Decimal("500.00")
    assert stats["doctor_load"][0]["appointments"] == 1
    assert stats["new_patients"] == 3
    filtered_stats = auth_client.get(
        "/admin/analytics",
        headers=admin,
        params={"days": 30},
    )
    assert filtered_stats.status_code == 200
    filtered = filtered_stats.json()
    assert filtered["new_patients"] == 3
    assert Decimal(filtered["revenue"]) == Decimal("500.00")
    assert sum(item["count"] for item in filtered["visits_per_week"]) == 1
    assert sum(Decimal(item["amount"]) for item in filtered["revenue_per_week"]) == Decimal("500.00")
    assert sum(item["count"] for item in filtered["new_patients_per_week"]) == 3
    assert filtered["appointments_by_status"] == [{"status": "completed", "count": 1}]
    assert auth_client.get(
        "/admin/analytics",
        headers=admin,
        params={"days": 91},
    ).status_code == 422

    billing = auth_client.get("/admin/billing/totals", headers=admin)
    assert billing.status_code == 200
    assert billing.json()["invoice_count"] == 1
    assert Decimal(billing.json()["paid_total"]) == Decimal("500.00")
    assert Decimal(billing.json()["due_total"]) == Decimal("0")

    notice = next(item for item in patient_notices if item["type"] == "appointment")
    marked = auth_client.patch(
        f"/notifications/{notice['id']}/read",
        headers=patient,
    )
    assert marked.status_code == 200
    assert marked.json()["is_read"] is True

    with test_sessions() as session:
        invoice_row = session.scalar(select(Invoice))
        assert invoice_row.status == "paid"
        payment_row = session.scalar(select(Payment))
        assert payment_row.invoice_id == invoice_row.id
