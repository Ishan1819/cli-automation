from celery import Celery
from app.core.config import get_settings


settings = get_settings()
broker = settings.redis_url if settings.redis_url else "memory://"
app = Celery(
    "clinic_automation",
    broker=broker,
    backend="rpc://",
    include=[
        "app.tasks.reminder_tasks",
        "app.tasks.google_calendar_tasks",
        "app.tasks.whatsapp_tasks",
    ],
)
app.conf.update(
    task_track_started=True,
    task_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    broker_connection_retry_on_startup=True,
)
app.conf.beat_schedule = {
    "process-due-reminders": {
        "task": "app.tasks.reminder_tasks.process_due_reminders",
        "schedule": 60.0,
    },
    "process-expired-waitlist-offers": {
        "task": "app.tasks.reminder_tasks.process_expired_waitlist_offers",
        "schedule": 60.0,
    },
    "process-google-calendar-sync": {
        "task": "app.tasks.google_calendar_tasks.process_pending_calendar_sync",
        "schedule": 60.0,
    },
    "process-due-appointment-notifications": {
        "task": "app.tasks.whatsapp_tasks.process_due_appointment_notifications",
        "schedule": 30.0,
    },
}
