import re

def admin_headers(client):
    response = client.post(
        "/auth/login",
        json={"email": "admin@example.com", "password": "test-password"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_admin_creates_doctor_who_can_log_in_and_manage_doctor(auth_client):
    headers = admin_headers(auth_client)
    created = auth_client.post(
        "/admin/doctors",
        headers=headers,
        json={
            "full_name": "Dr. Nisha Rao",
            "email": "nisha@example.com",
            "password": "doctor-password",
            "specialty": "Cardiology",
            "qualification": "MD",
            "experience_years": 8,
            "consultation_fee": "750.00",
            "room_no": "12",
        },
    )

    assert created.status_code == 201
    doctor = created.json()
    doctor_id = doctor["id"]
    assert doctor["email"] == "nisha@example.com"
    assert auth_client.get(f"/admin/doctors/{doctor_id}", headers=headers).status_code == 200

    login = auth_client.post(
        "/auth/login",
        json={"email": "nisha@example.com", "password": "doctor-password"},
    )
    assert login.status_code == 200
    assert login.json()["role"] == "doctor"

    updated = auth_client.put(
        f"/admin/doctors/{doctor_id}",
        headers=headers,
        json={"consultation_fee": "800.00"},
    )
    assert updated.status_code == 200
    assert updated.json()["consultation_fee"] == "800.00"

    deleted = auth_client.delete(f"/admin/doctors/{doctor_id}", headers=headers)
    assert deleted.status_code == 204
    assert auth_client.get(f"/admin/doctors/{doctor_id}", headers=headers).status_code == 404


def test_admin_can_manage_staff_and_patients(auth_client):
    headers = admin_headers(auth_client)
    staff = auth_client.post(
        "/admin/staff",
        headers=headers,
        json={
            "full_name": "Pooja Kale",
            "staff_role": "Nurse",
            "phone": "+919000000002",
            "joined_on": "2026-12-01",
        },
    )
    assert staff.status_code == 201
    staff_id = staff.json()["id"]
    assert auth_client.get(f"/admin/staff/{staff_id}", headers=headers).status_code == 200
    assert auth_client.put(
        f"/admin/staff/{staff_id}",
        headers=headers,
        json={"staff_role": "Receptionist"},
    ).json()["staff_role"] == "Receptionist"
    assert auth_client.get("/admin/staff", headers=headers).status_code == 200
    assert auth_client.delete(f"/admin/staff/{staff_id}", headers=headers).status_code == 204

    patient = auth_client.post(
        "/admin/patients",
        headers=headers,
        json={
            "full_name": "Sam Patient",
            "phone": "+919000000003",
            "blood_group": "O+",
        },
    )
    assert patient.status_code == 201
    patient_id = patient.json()["id"]
    assert auth_client.get(f"/admin/patients/{patient_id}", headers=headers).status_code == 200
    assert auth_client.put(
        f"/admin/patients/{patient_id}",
        headers=headers,
        json={"blood_group": "A+"},
    ).json()["blood_group"] == "A+"
    assert auth_client.get("/admin/patients", headers=headers).status_code == 200
    assert auth_client.delete(f"/admin/patients/{patient_id}", headers=headers).status_code == 204


def test_patient_can_read_and_update_only_their_profile(auth_client, caplog):
    caplog.set_level("INFO", logger="app.api.v1.auth")
    phone = "+919000000001"
    assert auth_client.post("/auth/send-otp", json={"phone": phone}).status_code == 200
    otp = re.search(r"OTP for \S+: (\d{6})", caplog.text).group(1)
    tokens = auth_client.post(
        "/auth/verify-otp",
        json={"phone": phone, "code": otp},
    ).json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    profile = auth_client.get("/patients/me/profile", headers=headers)
    assert profile.status_code == 200
    assert profile.json()["full_name"] == "Test Patient"

    updated = auth_client.patch(
        "/patients/me/profile",
        headers=headers,
        json={"full_name": "Updated Patient", "blood_group": "B+"},
    )
    assert updated.status_code == 200
    assert updated.json()["full_name"] == "Updated Patient"
    assert updated.json()["blood_group"] == "B+"


def test_admin_can_read_and_update_clinic_settings(auth_client):
    headers = admin_headers(auth_client)
    current = auth_client.get("/admin/clinic-settings", headers=headers)
    assert current.status_code == 200
    assert current.json()["clinic_name"] == "Test Clinic"

    updated = auth_client.put(
        "/admin/clinic-settings",
        headers=headers,
        json={
            "clinic_name": "Clinova Health Centre",
            "address": "12 Main Road",
            "phone": "+919000000000",
            "opening_time": "08:30:00",
            "closing_time": "18:30:00",
            "default_slot_minutes": 20,
            "reminders_enabled": False,
            "walkin_enabled": True,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["clinic_name"] == "Clinova Health Centre"
    assert updated.json()["default_slot_minutes"] == 20
    assert auth_client.get("/admin/clinic-settings", headers=headers).json()["walkin_enabled"] is True
