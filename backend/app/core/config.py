from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Clinic Automation"
    environment: str = "development"
    secret_key: str = "change-this-development-secret"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 30
    default_patient_clinic_name: str = "Test"
    database_url: str = "sqlite:///../data/clinic.db"
    cors_origins: str = "http://localhost:3000"
    nvidia_api_key: str = ""
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_model: str = "meta/llama-3.3-70b-instruct"
    redis_url: str = "redis://localhost:6379/0"
    smtp_server: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    email_from: str = ""
    reminder_hours_before: int = 24
    reminder_one_hour_before: int = 1
    reminder_retry_count: int = 3
    waitlist_offer_window_minutes: int = Field(default=30, gt=0)
    no_show_grace_period_minutes: int = Field(default=15, ge=0)
    clinic_breaks: str = ""
    admin_emails: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""
    google_token_encryption_key: str = ""
    clinic_location: str = ""
    clinic_timezone: str = "Asia/Kolkata"
    frontend_url: str = "http://localhost:3000"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
