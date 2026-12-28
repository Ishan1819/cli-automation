"""List patient and doctor accounts without exposing stored secrets."""

from sqlalchemy import and_, select

from app.database.connection import SessionLocal
from app.models.clinic import User
from app.models.clinic_management import Patient


def main() -> None:
    statement = (
        select(User, Patient.id)
        .outerjoin(
            Patient,
            and_(Patient.user_id == User.id, Patient.clinic_id == User.clinic_id),
        )
        .where(User.role.in_(("patient", "doctor")))
        .order_by(User.role, Clinic.name, User.full_name, User.id)
    )

    with SessionLocal() as db:
        accounts = db.execute(statement).all()

    for role, title in (("patient", "Patients"), ("doctor", "Doctors")):
        rows = [row for row in accounts if row[0].role == role]
        print(f"\n{title} ({len(rows)})")
        if not rows:
            print("  No accounts found.")
            continue

        print(f"{'ID':<7} {'Patient ID':<12} {'Name':<26} {'Email':<36} {'Status':<10} Sign-in")
        for user, patient_id in rows:
            account_id = str(user.id)
            profile_id = str(patient_id) if patient_id is not None else "-"
            name = user.full_name[:25]
            email = user.email[:35]
            status = "active" if user.is_active else "inactive"
            sign_in = "Email + OTP" if role == "patient" else "Email + password (not displayed)"
            print(
                f"{account_id:<7} {profile_id:<12} {name:<26} {email:<36} "
                f"{status:<10} {sign_in}"
            )

    print("\nPasswords, password hashes, OTPs, and session tokens are not displayed.")


if __name__ == "__main__":
    main()
