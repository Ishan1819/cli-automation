from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import get_settings
from app.database.connection import Base, engine
from sqlalchemy import Boolean, DateTime, Integer, String, Text, inspect
from app.models import clinic
from app.api.v1 import (
    auth,
    appointments,
    chat,
    doctors,
    google_calendar,
    health,
    patients,
    reminders,
    reports,
    visits,
    waitlist,
)


settings = get_settings()
app = FastAPI(title=settings.app_name)


def apply_additive_schema_migrations(connection):
    schema = inspect(connection)
    column_migrations = {
        "clinics": {
            "location": (String(500), None, True),
        },
        "users": {
            "specialty": (String(100), None, True),
        },
        "appointments": {
            "google_event_id": (String(255), None, True),
            "google_sync_status": (String(30), "'not_connected'", False),
            "google_sync_action": (String(20), None, True),
            "google_sync_attempts": (Integer(), "0", False),
            "google_sync_next_attempt_at": (DateTime(), None, True),
            "google_sync_last_error": (Text(), None, True),
            "cancellation_reason": (Text(), None, True),
            "cancelled_by_user_id": (Integer(), None, True),
            "no_show_confirmed_by_id": (Integer(), None, True),
            "no_show_confirmed_at": (DateTime(), None, True),
            "rescheduled_from_id": (Integer(), None, True),
            "google_calendar_consent": (Boolean(), "0", False),
        },
        "patient_visits": {
            "title": (String(200), None, True),
        },
        "waitlist_offers": {
            "duration_minutes": (Integer(), "15", False),
            "response_token_hash": (String(64), None, True),
        },
        "waitlist_audit": {
            "appointment_id": (Integer(), None, True),
        },
        "google_calendar_connections": {
            "encrypted_access_token": (Text(), None, True),
            "access_token_expires_at": (DateTime(), None, True),
        },
    }
    for table_name, columns in column_migrations.items():
        if not schema.has_table(table_name):
            continue
        existing_columns = {column["name"] for column in schema.get_columns(table_name)}
        for column_name, (column_type, default, nullable) in columns.items():
            if column_name in existing_columns:
                continue
            type_name = connection.dialect.type_compiler.process(column_type)
            definition = f"{column_name} {type_name}"
            if default is not None:
                definition += f" DEFAULT {default}"
            if not nullable:
                definition += " NOT NULL"
            connection.exec_driver_sql(f"ALTER TABLE {table_name} ADD COLUMN {definition}")

    if schema.has_table("waitlist_entries"):
        connection.exec_driver_sql(
            "UPDATE waitlist_entries SET status = 'waiting' WHERE status = 'active'"
        )
        connection.exec_driver_sql(
            "UPDATE waitlist_entries SET status = 'booked' WHERE status = 'converted'"
        )
        connection.exec_driver_sql(
            "UPDATE waitlist_entries SET status = 'left' WHERE status = 'cancelled'"
        )
        entry_columns = {column["name"] for column in schema.get_columns("waitlist_entries")}
        if "duration_minutes" in entry_columns:
            connection.exec_driver_sql(
                "UPDATE waitlist_entries SET duration_minutes = 15 "
                "WHERE status IN ('waiting', 'offer_sent')"
            )
    if schema.has_table("waitlist_offers"):
        connection.exec_driver_sql(
            "UPDATE waitlist_offers SET status = 'offer_sent' WHERE status = 'pending'"
        )
        connection.exec_driver_sql(
            "UPDATE waitlist_offers SET status = 'rejected' WHERE status = 'declined'"
        )
        connection.exec_driver_sql(
            "UPDATE waitlist_offers SET status = 'expired' WHERE status = 'superseded'"
        )
        connection.exec_driver_sql(
            "UPDATE waitlist_offers SET duration_minutes = 15 WHERE status = 'offer_sent'"
        )
    if schema.has_table("waitlist_entries") and schema.has_table("waitlist_offers"):
        connection.exec_driver_sql(
            """
            UPDATE waitlist_entries SET status = 'offer_sent'
            WHERE status = 'waiting' AND id IN (
                SELECT waitlist_entry_id FROM waitlist_offers WHERE status = 'offer_sent'
            )
            """
        )


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_origins.split(",")],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup():
    if settings.environment.lower() == "production":
        if settings.secret_key in ("change-this-development-secret", "replace-with-a-long-random-secret"):
            raise RuntimeError("SECRET_KEY must be configured in production")
        if not settings.cors_origins or "*" in settings.cors_origins:
            raise RuntimeError("Explicit CORS_ORIGINS are required in production")
    if str(engine.url).startswith("sqlite"):
        with engine.begin() as connection:
            visit_columns = connection.exec_driver_sql(
                "PRAGMA table_info(patient_visits)"
            ).all()
            if visit_columns and not any(column[1] == "follow_up_datetime" for column in visit_columns):
                connection.exec_driver_sql(
                    "ALTER TABLE patient_visits ADD COLUMN follow_up_datetime DATETIME"
                )
            table = connection.exec_driver_sql(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='appointments'"
            ).scalar()
            if table and "UNIQUE" in table.upper():
                indexes = connection.exec_driver_sql(
                    "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='appointments'"
                ).all()
                for (index_name,) in indexes:
                    if not index_name.startswith("sqlite_autoindex"):
                        connection.exec_driver_sql(f'DROP INDEX IF EXISTS "{index_name}"')
                connection.exec_driver_sql("ALTER TABLE appointments RENAME TO appointments_old_phase4")
                Base.metadata.create_all(bind=engine)
                connection.exec_driver_sql(
                    """
                    INSERT INTO appointments
                    (id, clinic_id, patient_id, doctor_id, scheduled_start, scheduled_end,
                     duration_minutes, status, reason, created_at, updated_at)
                    SELECT id, clinic_id, patient_id, doctor_id, scheduled_start, scheduled_end,
                           duration_minutes, status, reason, created_at, updated_at
                    FROM appointments_old_phase4
                    """
                )
                connection.exec_driver_sql("DROP TABLE appointments_old_phase4")
    with engine.begin() as connection:
        apply_additive_schema_migrations(connection)
    Base.metadata.create_all(bind=engine)


app.include_router(health.router, prefix="/api/v1")
app.include_router(auth.router, prefix="/api/v1")
app.include_router(patients.router, prefix="/api/v1")
app.include_router(appointments.router, prefix="/api/v1")
app.include_router(google_calendar.router, prefix="/api/v1")
app.include_router(visits.router, prefix="/api/v1")
app.include_router(doctors.router, prefix="/api/v1")
app.include_router(chat.router, prefix="/api/v1")
app.include_router(waitlist.router, prefix="/api/v1")
app.include_router(reminders.router, prefix="/api/v1")
app.include_router(reports.router, prefix="/api/v1")
