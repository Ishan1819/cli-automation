from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.scheduling import WaitlistEntry


def notify_next_waiting_patient(
    db: Session,
    doctor_id: int,
    preferred_date: date,
) -> WaitlistEntry | None:
    entry = db.scalar(
        select(WaitlistEntry)
        .where(
            WaitlistEntry.doctor_id == doctor_id,
            WaitlistEntry.preferred_date == preferred_date,
            WaitlistEntry.status == "waiting",
        )
        .order_by(WaitlistEntry.created_at, WaitlistEntry.id)
        .limit(1)
        .with_for_update()
    )
    if not entry:
        return None
    entry.status = "notified"
    entry.notified_at = datetime.now()
    db.flush()
    return entry
