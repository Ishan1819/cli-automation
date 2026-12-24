from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.permissions import require_roles
from app.database.connection import get_db
from app.models.clinic import User


router = APIRouter(prefix="/doctors", tags=["Doctors"])


@router.get("/")
def list_doctors(user: User = Depends(require_roles("doctor", "patient")),
                 db: Session = Depends(get_db)):
    doctors = db.scalars(
        select(User).where(
            User.clinic_id == user.clinic_id,
            User.role == "doctor",
            User.is_active == True,
        )
    ).all()
    return [
        {
            "id": doctor.id,
            "full_name": doctor.full_name,
            "email": doctor.email,
            "specialty": doctor.specialty,
        }
        for doctor in doctors
    ]
