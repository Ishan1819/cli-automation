from datetime import datetime

from sqlalchemy import select

from app.database.connection import SessionLocal
from app.models.clinic_management import Appointment
from app.services.google_calendar_service import sync_appointment_calendar
from app.tasks.celery_app import app


@app.task
def process_pending_calendar_sync():
    db = SessionLocal()
    try:
        now = datetime.utcnow()
        appointment_ids = db.scalars(
            select(Appointment.id)
            .where(
                Appointment.google_sync_status.in_(("pending", "retrying")),
                (
                    Appointment.google_sync_next_attempt_at.is_(None)
                    | (Appointment.google_sync_next_attempt_at <= now)
                ),
            )
            .order_by(Appointment.id)
            .limit(100)
        ).all()
        results = {
            "synced": 0,
            "retrying": 0,
            "failed": 0,
            "not_connected": 0,
        }
        for appointment_id in appointment_ids:
            result = sync_appointment_calendar(db, appointment_id)
            if result in results:
                results[result] += 1
        return results
    finally:
        db.close()
