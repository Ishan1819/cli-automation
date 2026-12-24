from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import get_settings
from app.database.connection import Base, engine
from sqlalchemy import text
from app.models import clinic
from app.api.v1 import auth, health, patients, appointments, visits, doctors, chat, waitlist, reminders, reports


settings = get_settings()
app = FastAPI(title=settings.app_name)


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
            user_columns = connection.exec_driver_sql("PRAGMA table_info(users)").all()
            if user_columns and not any(column[1] == "specialty" for column in user_columns):
                connection.exec_driver_sql(
                    "ALTER TABLE users ADD COLUMN specialty VARCHAR(100)"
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
    Base.metadata.create_all(bind=engine)


app.include_router(health.router, prefix="/api/v1")
app.include_router(auth.router, prefix="/api/v1")
app.include_router(patients.router, prefix="/api/v1")
app.include_router(appointments.router, prefix="/api/v1")
app.include_router(visits.router, prefix="/api/v1")
app.include_router(doctors.router, prefix="/api/v1")
app.include_router(chat.router, prefix="/api/v1")
app.include_router(waitlist.router, prefix="/api/v1")
app.include_router(reminders.router, prefix="/api/v1")
app.include_router(reports.router, prefix="/api/v1")
