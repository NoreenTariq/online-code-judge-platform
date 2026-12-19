from functools import lru_cache
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    APP_ENV: str = "development"
    LOG_LEVEL: str = "INFO"

    SECRET_KEY: str = "dev-only-insecure-secret-key-change-in-production"
    SESSION_COOKIE_SECURE: bool = False
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    CORS_ORIGINS: str = "http://localhost:3000"

    ADMIN_EMAIL: str = "admin@codejudge.local"
    ADMIN_PASSWORD: str = "AdminChangeMe123!"
    ADMIN_NAME: str = "Platform Admin"
    SEED_DEMO: bool = True

    DATABASE_URL: str = "postgresql+psycopg://ocj_user:ocj_dev_password@db:5432/ocj_db"
    REDIS_URL: str = "redis://redis:6379/0"
    CELERY_BROKER_URL: str = "redis://redis:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://redis:6379/2"

    RUNNER_URL: str = "http://runner:2000"
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "llama-3.3-70b-versatile"
    GROQ_TIMEOUT_SECONDS: int = 20
    AI_JUDGE_ENABLED: bool = True

    SMTP_HOST: str = "mailpit"
    SMTP_PORT: int = 1025
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_TLS: bool = False
    SMTP_FROM: str = "noreply@codejudge.local"

    FRONTEND_URL: str = "http://localhost:3000"

    @field_validator("APP_ENV")
    @classmethod
    def validate_env(cls, v: str) -> str:
        return v.lower().strip()

    def validate_production_safety(self) -> None:
        if self.APP_ENV == "production":
            if not self.SECRET_KEY or "dev-only-insecure" in self.SECRET_KEY or len(self.SECRET_KEY) < 32:
                raise RuntimeError("SECRET_KEY must be a strong 32+ char secret in production")
            if not self.ADMIN_PASSWORD or self.ADMIN_PASSWORD == "AdminChangeMe123!" or len(self.ADMIN_PASSWORD) < 12:
                raise RuntimeError("ADMIN_PASSWORD must be explicitly set (>=12 chars) in production")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
