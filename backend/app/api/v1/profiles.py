from datetime import datetime, time, timezone

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.permissions import require_role
from app.core.security import hash_password
from app.database.connection import get_db
from app.models.profiles import ClinicSettings, DoctorProfile, PatientProfile, StaffProfile
from app.models.scheduling import Appointment
from app.models.user import User
from app.schemas.profiles import (
    ClinicSettingsResponse,
    ClinicSettingsUpdate,
    DoctorCreate,
    DoctorProfileUpdate,
    DoctorResponse,
    DoctorUpdate,
    PatientCreate,
    PatientResponse,
    PatientUpdate,
    StaffCreate,
    StaffResponse,
    StaffUpdate,
)
from app.services.notifications import create_notification
from app.storage import ALLOWED_AVATAR_TYPES, MAX_AVATAR_BYTES, UPLOAD_DIR


admin_router = APIRouter(prefix="/admin", tags=["Admin management"])
patients_router = APIRouter(prefix="/patients", tags=["Patient profile"])


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _commit(db: Session):
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with that email or phone already exists",
        ) from exc


def _patient_data(profile: PatientProfile, user: User) -> dict:
    return {
        "id": profile.id,
        "user_id": user.id,
        "full_name": user.full_name,
        "email": user.email,
        "phone": user.phone,
        "date_of_birth": profile.date_of_birth,
        "gender": profile.gender,
        "blood_group": profile.blood_group,
        "address": profile.address,
        "emergency_contact_name": profile.emergency_contact_name,
        "emergency_contact_phone": profile.emergency_contact_phone,
        "is_active": user.is_active,
        "created_at": profile.created_at,
    }


@patients_router.get("/", response_model=list[PatientResponse])
def list_doctor_patients(
    search: str | None = Query(default=None, max_length=120),
    user: User = Depends(require_role("doctor")),
    db: Session = Depends(get_db),
):
    doctor = db.scalar(select(DoctorProfile).where(DoctorProfile.user_id == user.id))
    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor profile not found")
    query = (
        select(PatientProfile, User)
        .join(User, User.id == PatientProfile.user_id)
        .join(Appointment, Appointment.patient_id == PatientProfile.id)
        .where(Appointment.doctor_id == doctor.id)
        .distinct()
        .order_by(User.full_name)
    )
    if search and search.strip():
        query = query.where(User.full_name.ilike(f"%{search.strip()}%"))
    rows = db.execute(query).all()
    return [_patient_data(profile, account) for profile, account in rows]


def _doctor_data(profile: DoctorProfile, user: User) -> dict:
    return {
        "id": profile.id,
        "user_id": user.id,
        "full_name": user.full_name,
        "email": user.email,
        "phone": user.phone,
        "profile_picture": user.profile_picture,
        "specialty": profile.specialty,
        "qualification": profile.qualification,
        "opening_hours": profile.opening_hours,
        "experience_years": profile.experience_years,
        "consultation_fee": profile.consultation_fee,
        "room_no": profile.room_no,
        "is_active": profile.is_active,
        "created_at": profile.created_at,
    }


def _staff_data(profile: StaffProfile, user: User) -> dict:
    return {
        "id": profile.id,
        "user_id": user.id,
        "full_name": user.full_name,
        "email": user.email,
        "phone": user.phone,
        "staff_role": profile.staff_role,
        "joined_on": profile.joined_on,
        "is_active": profile.is_active,
        "created_at": profile.created_at,
    }


def _doctor_row(db: Session, doctor_id: int):
    row = db.execute(
        select(DoctorProfile, User)
        .join(User, User.id == DoctorProfile.user_id)
        .where(DoctorProfile.id == doctor_id)
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="Doctor not found")
    return row


def _staff_row(db: Session, staff_id: int):
    row = db.execute(
        select(StaffProfile, User)
        .join(User, User.id == StaffProfile.user_id)
        .where(StaffProfile.id == staff_id)
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="Staff member not found")
    return row


def _patient_row(db: Session, patient_id: int):
    row = db.execute(
        select(PatientProfile, User)
        .join(User, User.id == PatientProfile.user_id)
        .where(PatientProfile.id == patient_id)
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="Patient not found")
    return row


doctor_router = APIRouter(prefix="/doctors", tags=["Doctor profile"])


@doctor_router.get("/me", response_model=DoctorResponse)
def get_my_doctor_profile(
    user: User = Depends(require_role("doctor")),
    db: Session = Depends(get_db),
):
    profile = db.scalar(select(DoctorProfile).where(DoctorProfile.user_id == user.id))
    if not profile:
        raise HTTPException(status_code=404, detail="Doctor profile not found")
    return _doctor_data(profile, user)


@doctor_router.patch("/me", response_model=DoctorResponse)
def update_my_doctor_profile(
    payload: DoctorProfileUpdate,
    user: User = Depends(require_role("doctor")),
    db: Session = Depends(get_db),
):
    profile = db.scalar(select(DoctorProfile).where(DoctorProfile.user_id == user.id))
    if not profile:
        raise HTTPException(status_code=404, detail="Doctor profile not found")

    changes = payload.model_dump(exclude_unset=True)
    if any(changes.get(key) is None for key in ("full_name", "email", "specialty", "consultation_fee") if key in changes):
        raise HTTPException(
            status_code=422,
            detail="Full name, email, specialty, and consultation fee cannot be null",
        )

    if "full_name" in changes:
        user.full_name = changes.pop("full_name")
    if "email" in changes:
        email = changes.pop("email")
        user.email = str(email).lower() if email else None
    if "phone" in changes:
        phone = changes.pop("phone")
        user.phone = phone.strip() if phone else None
    if "password" in changes:
        user.password_hash = hash_password(changes.pop("password"))
    for key, value in changes.items():
        setattr(profile, key, value)

    try:
        _commit(db)
    except IntegrityError:
        raise HTTPException(status_code=409, detail="A user with that email or phone already exists") from None
    return _doctor_data(profile, user)


def _store_avatar(file: UploadFile, user_id: int) -> str:
    content_type = file.content_type or ""
    extension = ALLOWED_AVATAR_TYPES.get(content_type)
    if not extension:
        raise HTTPException(status_code=400, detail="Profile picture must be a JPEG, PNG, WebP, or GIF image.")
    contents = file.file.read(MAX_AVATAR_BYTES + 1)
    if len(contents) > MAX_AVATAR_BYTES:
        raise HTTPException(status_code=400, detail="Profile picture must be 2 MB or smaller.")
    filename = f"doctor_{user_id}{extension}"
    (UPLOAD_DIR / filename).write_bytes(contents)
    return f"/uploads/{filename}"


@doctor_router.post("/me/avatar")
def upload_my_avatar(
    file: UploadFile = File(...),
    user: User = Depends(require_role("doctor")),
    db: Session = Depends(get_db),
):
    profile_picture = _store_avatar(file, user.id)
    user.profile_picture = profile_picture
    _commit(db)
    return {"profile_picture": profile_picture}


@admin_router.get("/doctors", response_model=list[DoctorResponse])
def list_doctors(
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(DoctorProfile, User)
        .join(User, User.id == DoctorProfile.user_id)
        .order_by(DoctorProfile.id)
    )
    return [_doctor_data(profile, user) for profile, user in rows]


@admin_router.get("/doctors/{doctor_id}", response_model=DoctorResponse)
def get_doctor(
    doctor_id: int,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    profile, user = _doctor_row(db, doctor_id)
    return _doctor_data(profile, user)


@admin_router.post("/doctors", response_model=DoctorResponse, status_code=status.HTTP_201_CREATED)
def create_doctor(
    payload: DoctorCreate,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    user = User(
        role="doctor",
        full_name=payload.full_name,
        email=str(payload.email).lower(),
        phone=payload.phone,
        password_hash=hash_password(payload.password),
        is_active=payload.is_active,
        created_at=_now(),
    )
    db.add(user)
    try:
        db.flush()
        profile = DoctorProfile(
            user_id=user.id,
            specialty=payload.specialty,
            qualification=payload.qualification,
            experience_years=payload.experience_years,
            consultation_fee=payload.consultation_fee,
            room_no=payload.room_no,
            is_active=payload.is_active,
            created_at=_now(),
        )
        db.add(profile)
        db.flush()
        result = _doctor_data(profile, user)
        _commit(db)
        return result
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A user with that email or phone already exists") from exc


@admin_router.put("/doctors/{doctor_id}", response_model=DoctorResponse)
def update_doctor(
    doctor_id: int,
    payload: DoctorUpdate,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    profile, user = _doctor_row(db, doctor_id)
    previous = {
        "full_name": user.full_name,
        "email": user.email,
        "phone": user.phone,
        "specialty": profile.specialty,
        "qualification": profile.qualification,
        "opening_hours": profile.opening_hours,
        "experience_years": profile.experience_years,
        "consultation_fee": profile.consultation_fee,
        "room_no": profile.room_no,
    }
    changes = payload.model_dump(exclude_unset=True)
    for key in ("full_name", "email", "specialty", "consultation_fee", "is_active"):
        if key in changes and changes[key] is None:
            raise HTTPException(status_code=422, detail=f"{key} cannot be null")

    if "full_name" in changes:
        user.full_name = changes.pop("full_name")
    if "email" in changes:
        user.email = str(changes.pop("email")).lower()
    if "phone" in changes:
        user.phone = changes.pop("phone")
    if "password" in changes:
        user.password_hash = hash_password(changes.pop("password"))
    if "is_active" in changes:
        user.is_active = changes["is_active"]
    for key, value in changes.items():
        setattr(profile, key, value)
    if "is_active" in payload.model_fields_set:
        profile.is_active = payload.is_active
    current = {
        "full_name": user.full_name,
        "email": user.email,
        "phone": user.phone,
        "specialty": profile.specialty,
        "qualification": profile.qualification,
        "opening_hours": profile.opening_hours,
        "experience_years": profile.experience_years,
        "consultation_fee": profile.consultation_fee,
        "room_no": profile.room_no,
    }
    labels = {
        "full_name": "Full name",
        "email": "Email",
        "phone": "Phone",
        "specialty": "Specialty",
        "qualification": "Qualification",
        "opening_hours": "Working hours",
        "experience_years": "Experience",
        "consultation_fee": "Consultation fee",
        "room_no": "Room",
    }
    changed_fields = [
        f"{labels[key]}: {previous[key] if previous[key] is not None else 'not set'} -> "
        f"{current[key] if current[key] is not None else 'not set'}"
        for key in labels
        if previous[key] != current[key]
    ]
    if changed_fields:
        create_notification(
            db,
            user_id=user.id,
            notification_type="profile_updated",
            title="Your profile was updated by the administrator",
            message="The administrator changed the following fields:\n"
            + "\n".join(f"- {item}" for item in changed_fields),
        )
    _commit(db)
    return _doctor_data(profile, user)


@admin_router.delete("/doctors/{doctor_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_doctor(
    doctor_id: int,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    profile, user = _doctor_row(db, doctor_id)
    db.delete(profile)
    db.delete(user)
    _commit(db)


@admin_router.get("/staff", response_model=list[StaffResponse])
def list_staff(
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(StaffProfile, User)
        .join(User, User.id == StaffProfile.user_id)
        .order_by(StaffProfile.id)
    )
    return [_staff_data(profile, user) for profile, user in rows]


@admin_router.get("/staff/{staff_id}", response_model=StaffResponse)
def get_staff(
    staff_id: int,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    profile, user = _staff_row(db, staff_id)
    return _staff_data(profile, user)


@admin_router.post("/staff", response_model=StaffResponse, status_code=status.HTTP_201_CREATED)
def create_staff(
    payload: StaffCreate,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    is_pharmacist = payload.staff_role.casefold() == "pharmacist"
    user = User(
        role="pharmacist" if is_pharmacist else "staff",
        full_name=payload.full_name,
        email=str(payload.email).lower() if payload.email else None,
        phone=payload.phone,
        password_hash=hash_password(payload.password) if is_pharmacist and payload.password else None,
        is_active=payload.is_active,
        created_at=_now(),
    )
    db.add(user)
    try:
        db.flush()
        profile = StaffProfile(
            user_id=user.id,
            staff_role=payload.staff_role,
            joined_on=payload.joined_on,
            is_active=payload.is_active,
            created_at=_now(),
        )
        db.add(profile)
        db.flush()
        result = _staff_data(profile, user)
        _commit(db)
        return result
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A user with that email or phone already exists") from exc


@admin_router.put("/staff/{staff_id}", response_model=StaffResponse)
def update_staff(
    staff_id: int,
    payload: StaffUpdate,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    profile, user = _staff_row(db, staff_id)
    changes = payload.model_dump(exclude_unset=True)
    if any(changes.get(key) is None for key in ("full_name", "staff_role", "is_active") if key in changes):
        raise HTTPException(status_code=422, detail="Name, staff role, and active status cannot be null")

    role = changes.get("staff_role", profile.staff_role)
    is_pharmacist = role.casefold() == "pharmacist"
    email = changes.get("email", user.email)
    password = changes.get("password")
    effective_password = password if "password" in changes else user.password_hash
    if is_pharmacist and (not email or not effective_password):
        raise HTTPException(status_code=422, detail="Pharmacists need an email and password to sign in")

    if "full_name" in changes:
        user.full_name = changes.pop("full_name")
    if "email" in changes:
        email = changes.pop("email")
        user.email = str(email).lower() if email else None
    if "phone" in changes:
        user.phone = changes.pop("phone")
    if "password" in changes:
        password = changes.pop("password")
        user.password_hash = hash_password(password) if is_pharmacist and password else None
    if "staff_role" in changes:
        profile.staff_role = changes.pop("staff_role")
    if "joined_on" in changes:
        profile.joined_on = changes.pop("joined_on")
    if "is_active" in changes:
        profile.is_active = changes["is_active"]
        user.is_active = changes["is_active"]
    user.role = "pharmacist" if is_pharmacist else "staff"
    if not is_pharmacist:
        user.password_hash = None
    _commit(db)
    return _staff_data(profile, user)


@admin_router.delete("/staff/{staff_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_staff(
    staff_id: int,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    profile, user = _staff_row(db, staff_id)
    db.delete(profile)
    db.delete(user)
    _commit(db)


@admin_router.get("/patients", response_model=list[PatientResponse])
def list_patients(
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(PatientProfile, User)
        .join(User, User.id == PatientProfile.user_id)
        .order_by(PatientProfile.id)
    )
    return [_patient_data(profile, user) for profile, user in rows]


@admin_router.get("/patients/{patient_id}", response_model=PatientResponse)
def get_patient(
    patient_id: int,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    profile, user = _patient_row(db, patient_id)
    return _patient_data(profile, user)


@admin_router.post("/patients", response_model=PatientResponse, status_code=status.HTTP_201_CREATED)
def create_patient(
    payload: PatientCreate,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    user = User(
        role="patient",
        full_name=payload.full_name,
        email=str(payload.email).lower() if payload.email else None,
        phone=payload.phone.strip(),
        password_hash=None,
        is_active=True,
        created_at=_now(),
    )
    db.add(user)
    try:
        db.flush()
        profile = PatientProfile(
            user_id=user.id,
            date_of_birth=payload.date_of_birth,
            gender=payload.gender,
            blood_group=payload.blood_group,
            address=payload.address,
            emergency_contact_name=payload.emergency_contact_name,
            emergency_contact_phone=payload.emergency_contact_phone,
            created_at=_now(),
        )
        db.add(profile)
        db.flush()
        result = _patient_data(profile, user)
        _commit(db)
        return result
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A user with that email or phone already exists") from exc


@admin_router.put("/patients/{patient_id}", response_model=PatientResponse)
def update_patient(
    patient_id: int,
    payload: PatientUpdate,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    profile, user = _patient_row(db, patient_id)
    changes = payload.model_dump(exclude_unset=True)
    if any(changes.get(key) is None for key in ("full_name", "phone") if key in changes):
        raise HTTPException(status_code=422, detail="Name and phone cannot be null")
    if "full_name" in changes:
        user.full_name = changes.pop("full_name")
    if "phone" in changes:
        user.phone = changes.pop("phone").strip()
    if "email" in changes:
        email = changes.pop("email")
        user.email = str(email).lower() if email else None
    for key, value in changes.items():
        setattr(profile, key, value)
    _commit(db)
    return _patient_data(profile, user)


@admin_router.delete("/patients/{patient_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_patient(
    patient_id: int,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    profile, user = _patient_row(db, patient_id)
    db.delete(profile)
    db.delete(user)
    _commit(db)


@patients_router.get("/me/profile", response_model=PatientResponse)
def get_my_profile(
    user: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    profile = db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
    if not profile:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    return _patient_data(profile, user)


@patients_router.patch("/me/profile", response_model=PatientResponse)
def update_my_profile(
    payload: PatientUpdate,
    user: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    profile = db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
    if not profile:
        raise HTTPException(status_code=404, detail="Patient profile not found")

    changes = payload.model_dump(exclude_unset=True)
    if any(changes.get(key) is None for key in ("full_name", "phone") if key in changes):
        raise HTTPException(status_code=422, detail="Name and phone cannot be null")
    if "full_name" in changes:
        user.full_name = changes.pop("full_name")
    if "phone" in changes:
        user.phone = changes.pop("phone").strip()
    if "email" in changes:
        email = changes.pop("email")
        user.email = str(email).lower() if email else None
    for key, value in changes.items():
        setattr(profile, key, value)
    _commit(db)
    return _patient_data(profile, user)


@admin_router.get("/clinic-settings", response_model=ClinicSettingsResponse)
def get_clinic_settings(
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    settings = db.scalar(select(ClinicSettings).order_by(ClinicSettings.id).limit(1))
    if not settings:
        raise HTTPException(status_code=404, detail="Clinic settings are not configured")
    return settings


@admin_router.put("/clinic-settings", response_model=ClinicSettingsResponse)
def update_clinic_settings(
    payload: ClinicSettingsUpdate,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    settings = db.scalar(select(ClinicSettings).order_by(ClinicSettings.id).limit(1))
    if not settings:
        settings = ClinicSettings(
            id=1,
            clinic_name=payload.clinic_name,
            opening_time=payload.opening_time,
            closing_time=payload.closing_time,
            default_slot_minutes=payload.default_slot_minutes,
            reminders_enabled=payload.reminders_enabled,
            walkin_enabled=payload.walkin_enabled,
            created_at=_now(),
        )
        db.add(settings)
    for key, value in payload.model_dump().items():
        setattr(settings, key, value)
    _commit(db)
    return settings
