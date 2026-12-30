from contextlib import asynccontextmanager
import logging
import logging
import time

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    force=True,
)

from app.api.v1.auth import router as auth_router
from app.api.v1.appointments import router as appointments_router
from app.api.v1.admin_analytics import router as admin_analytics_router
from app.api.v1.billing import router as billing_router
from app.api.v1.consultations import router as consultations_router
from app.api.v1.feedback import router as feedback_router
from app.api.v1.health import router as health_router
from app.api.v1.notifications import router as notifications_router
from app.api.v1.profiles import admin_router, doctor_router, patients_router
from app.api.v1.pharmacy import router as pharmacy_router
from app.api.v1.scheduling import router as scheduling_router
from app.api.v1.waitlist import router as waitlist_router
from app.api.v1.whatsapp import router as whatsapp_router
from app.core.config import get_settings
from app.database.connection import ensure_profile_picture_column
from app.storage import UPLOAD_DIR


settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_profile_picture_column()
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")
logger = logging.getLogger("app.http")


@app.middleware("http")
async def log_http_requests(request, call_next):
    started_at = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        logger.exception(
            "%s %s failed after %d ms",
            request.method,
            request.url.path,
            elapsed_ms,
        )
        raise

    elapsed_ms = int((time.perf_counter() - started_at) * 1000)
    logger.info(
        "%s %s -> %d (%d ms)",
        request.method,
        request.url.path,
        response.status_code,
        elapsed_ms,
    )
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router)
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(doctor_router)
app.include_router(patients_router)
app.include_router(scheduling_router)
app.include_router(appointments_router)
app.include_router(consultations_router)
app.include_router(feedback_router)
app.include_router(pharmacy_router)
app.include_router(billing_router)
app.include_router(notifications_router)
app.include_router(admin_analytics_router)
app.include_router(waitlist_router)
app.include_router(whatsapp_router)
