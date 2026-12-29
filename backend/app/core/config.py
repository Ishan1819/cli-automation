from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parents[2]
DATABASE_DIR = BACKEND_DIR / "data"


class Settings(BaseSettings):
    app_name: str = "Clinova API"
    environment: str = "development"
    secret_key: str = "change-this-development-secret"
    database_url: str = f"sqlite:///{(DATABASE_DIR / 'clinova.db').as_posix()}"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30
    redis_url: str = "redis://localhost:6379/0"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    phone_default_country_code: str = "+91"
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_whatsapp_number: str = ""
    twilio_whatsapp_booking_template_sid: str = ""
    twilio_whatsapp_reminder_template_sid: str = ""
    twilio_whatsapp_feedback_template_sid: str = ""
    frontend_url: str = ""

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
