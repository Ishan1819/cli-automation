from celery import Celery

from app.core.config import get_settings


settings = get_settings()
app = Celery(
    "clinic_automation_whatsapp",
    broker=settings.redis_url,
    backend="rpc://",
    include=["app.tasks.whatsapp_tasks"],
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
    "process-due-appointment-notifications": {
        "task": "app.tasks.whatsapp_tasks.process_due_appointment_notifications",
        "schedule": 30.0,
    },
}
