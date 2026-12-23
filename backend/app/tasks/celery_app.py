from celery import Celery
from app.core.config import get_settings


settings = get_settings()
broker = settings.redis_url if settings.redis_url else "memory://"
app = Celery(
    "clinic_automation",
    broker=broker,
    backend="rpc://",
    include=["app.tasks.reminder_tasks"],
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
}
