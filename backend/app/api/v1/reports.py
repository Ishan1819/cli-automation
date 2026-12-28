from datetime import date
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from app.agents.reporting_agent import generate_report_observations
from app.core.permissions import require_roles
from app.database.connection import get_db
from app.models.clinic import User
from app.services.reporting_service import build_daily_report


router = APIRouter(prefix="/reports", tags=["Reports"])


@router.get("/daily")
def daily_report(
    report_date: date = Query(default_factory=date.today),
    include_observations: bool = Query(default=True),
    user: User = Depends(require_roles("doctor")),
    db: Session = Depends(get_db),
):
    metrics = build_daily_report(db, user.clinic_id, report_date)
    observations = generate_report_observations(metrics) if include_observations else None
    return {**metrics, "observations": observations}
