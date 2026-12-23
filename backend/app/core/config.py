from functools import lru_cache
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
    reminder_retry_count: int = 3

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
