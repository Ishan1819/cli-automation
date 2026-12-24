from datetime import datetime
from celery.exceptions import Retry
from sqlalchemy import select
from app.core.config import get_settings
from app.database.connection import SessionLocal
from app.models.clinic import User
from app.models.clinic_management import Appointment, Patient, Reminder
from app.services.appointment_service import BOOKING_STATUSES
from app.services.waitlist_service import expire_pending_offers, notify_waitlist_offer
from app.services.notification_service import notification_provider
from app.tasks.celery_app import app


@app.task(bind=True, autoretry_for=(Exception,), retry_backoff=True,
          retry_backoff_max=900, max_retries=3)
def send_reminder(self, reminder_id: int):
    db = SessionLocal()
    try:
        reminder = db.get(Reminder, reminder_id)
        if not reminder or reminder.status in ("sent", "cancelled"):
            return {"status": reminder.status if reminder else "missing"}
        patient = db.get(Patient, reminder.patient_id)
        account = db.get(User, patient.user_id) if patient else None
        appointment = db.get(Appointment, reminder.appointment_id) if reminder.appointment_id else None
        if not account or not appointment:
            reminder.status = "failed"
            reminder.last_error = "Recipient or appointment no longer exists"
            db.commit()
            return {"status": "failed"}

        if appointment.status not in BOOKING_STATUSES:
            reminder.status = "cancelled"
            db.commit()
            return {"status": "cancelled"}

        reminder.attempts += 1
        try:
            subject = (
                "Appointment confirmation"
                if reminder.reminder_type == "appointment_confirmation"
                else "Appointment reminder"
            )
            settings = get_settings()
            hours_before = (
                settings.reminder_one_hour_before
                if reminder.reminder_type == "appointment_one_hour_before"
                else settings.reminder_hours_before
            )
            timing = f"in about {hours_before} hour(s)"
            body = (
                f"Hello {account.full_name},\n\n"
                f"This is a reminder for your clinic appointment {timing}, on "
                f"{appointment.scheduled_start.strftime('%Y-%m-%d %H:%M')}.\n"
            )
            notification_provider.send_email(account.email, subject, body)
            reminder.status = "sent"
            reminder.sent_at = datetime.utcnow()
            reminder.last_error = None
            db.commit()
            return {"status": "sent"}
        except Exception as exc:
            reminder.status = "retrying"
            reminder.last_error = str(exc)
            db.commit()
            raise
    finally:
        db.close()


@app.task
def process_due_reminders():
    db = SessionLocal()
    try:
        now = datetime.utcnow()
        due = db.scalars(
            select(Reminder).where(
                Reminder.status.in_(["scheduled", "retrying"]),
                Reminder.scheduled_for <= now,
            )
        ).all()
        ids = []
        for reminder in due:
            reminder.status = "queued"
            db.commit()
            send_reminder.delay(reminder.id)
            ids.append(reminder.id)
        return {"queued": ids}
    finally:
        db.close()


@app.task
def process_expired_waitlist_offers():
    db = SessionLocal()
    try:
        offers = expire_pending_offers(db)
        db.commit()
        notification_statuses = [
            {"offer_id": offer.id, "status": notify_waitlist_offer(db, offer)}
            for offer in offers
        ]
        return {"offers_sent": notification_statuses}
    finally:
        db.close()
