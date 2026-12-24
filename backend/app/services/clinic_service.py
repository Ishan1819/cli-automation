import logging

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.clinic import Clinic


logger = logging.getLogger(__name__)


def get_default_clinic(db: Session, unavailable_detail: str) -> Clinic:
    clinic_name = get_settings().default_patient_clinic_name
    clinics = db.scalars(
        select(Clinic).where(
            Clinic.name == clinic_name,
            Clinic.is_active.is_(True),
        ).limit(2)
    ).all()
    if len(clinics) != 1:
        logger.error(
            "Configured default clinic is missing or ambiguous (match_count=%s)",
            len(clinics),
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=unavailable_detail,
        )
    return clinics[0]
