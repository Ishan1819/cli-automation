"""Preview or merge clinic-scoped records into the configured default clinic."""

import argparse

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.connection import SessionLocal
from app.models.clinic import Clinic, PatientLoginOTP, User
from app.models.clinic_management import (
    Appointment,
    ChatMessage,
    Patient,
    PatientVisit,
    Reminder,
    WaitlistAudit,
    WaitlistEntry,
    WaitlistOffer,
)


CLINIC_SCOPED_MODELS = (
    User,
    PatientLoginOTP,
    Patient,
    Appointment,
    PatientVisit,
    ChatMessage,
    WaitlistEntry,
    WaitlistOffer,
    WaitlistAudit,
    Reminder,
)


def duplicate_group_count(db: Session, columns, condition=None) -> int:
    statement = select(*columns, func.count()).group_by(*columns).having(func.count() > 1)
    if condition is not None:
        statement = statement.where(condition)
    return len(db.execute(statement).all())


def find_merge_conflicts(db: Session) -> dict[str, int]:
    return {
        name: count
        for name, count in {
            "patient profiles": duplicate_group_count(db, [Patient.user_id]),
            "waitlist entries": duplicate_group_count(
                db,
                [WaitlistEntry.patient_id, WaitlistEntry.doctor_id],
                WaitlistEntry.doctor_id.is_not(None),
            ),
            "appointment reminders": duplicate_group_count(
                db,
                [Reminder.appointment_id, Reminder.reminder_type],
                Reminder.appointment_id.is_not(None),
            ),
        }.items()
        if count
    }


def merge_clinic_records(db: Session, primary_clinic_id: int) -> None:
    conflicts = find_merge_conflicts(db)
    if conflicts:
        details = ", ".join(f"{count} duplicate {name}" for name, count in conflicts.items())
        raise ValueError(f"Cannot merge safely: {details}. Resolve duplicates first.")

    try:
        for model in CLINIC_SCOPED_MODELS:
            db.execute(update(model).values(clinic_id=primary_clinic_id))
        db.execute(delete(Clinic).where(Clinic.id != primary_clinic_id))
        db.commit()
    except Exception:
        db.rollback()
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply the merge after an explicit confirmation",
    )
    args = parser.parse_args()

    with SessionLocal() as db:
        clinic_name = get_settings().default_patient_clinic_name
        matching_clinics = db.scalars(
            select(Clinic).where(
                Clinic.name == clinic_name,
                Clinic.is_active.is_(True),
            ).limit(2)
        ).all()
        if len(matching_clinics) != 1:
            raise SystemExit(
                "The configured default clinic is missing or ambiguous. "
                "Check DEFAULT_PATIENT_CLINIC_NAME before continuing."
            )

        primary_clinic = matching_clinics[0]
        clinic_count = db.scalar(select(func.count()).select_from(Clinic)) or 0
        conflicts = find_merge_conflicts(db)
        print(f"Clinics in database: {clinic_count}")
        print("All patient, doctor, appointment, visit, waitlist, and reminder records")
        print("will be assigned to the configured default clinic.")
        if conflicts:
            details = ", ".join(f"{count} duplicate {name}" for name, count in conflicts.items())
            raise SystemExit(f"Cannot merge safely: {details}. Resolve duplicates first.")

        if clinic_count == 1:
            print("The database already contains one clinic; no changes are needed.")
            return
        if not args.apply:
            print("Dry run only; no data was changed.")
            print("Back up the configured database, then rerun with --apply to merge.")
            return

        confirmation = input("Type MERGE to move records and remove extra clinic rows: ")
        if confirmation != "MERGE":
            print("Cancelled; no data was changed.")
            return

        try:
            merge_clinic_records(db, primary_clinic.id)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc

        print("Clinic records merged successfully. Users must sign in again.")


if __name__ == "__main__":
    main()
