"""Settings, read from legal-cms/.env (or the process environment).

The API connects ONLY as APP_DB_USER (app_api). The owner credentials in .env
(POSTGRES_USER / POSTGRES_PASSWORD) are deliberately not part of this model.
"""
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]          # legal-cms/


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore")

    db_host: str = "localhost"
    db_port: int = 5433
    postgres_db: str = "legal_cms"
    app_db_user: str = "app_api"
    app_db_password: SecretStr = SecretStr("")
    db_pool_min: int = 1
    db_pool_max: int = 10

    jwt_secret: SecretStr = SecretStr("")
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60

    cors_origins: str = "http://localhost:5173"           # comma-separated

    max_upload_bytes: int = 10 * 1024 * 1024
    nlp_on_upload: bool = True                              # analyse each upload in a background task
    nlp_workers: int = Field(2, ge=1, le=8)                 # analysis threads in the API process
    nlp_stale_minutes: int = Field(5, ge=1)                 # a Processing run older than this is reclaimed
    nlp_run_as: str = "admin.office"                        # admin login for `make nlp-run` and the startup sweep
    login_max_failures: int = 5
    login_lock_minutes: int = 15
    page_size_max: int = Field(100, ge=1)

    # AI assistant (POST /chat). Answers come from Groq; only records the asking user may read are sent.
    groq_api_key: SecretStr = SecretStr("")                 # empty = assistant switched off (503)
    groq_model: str = "openai/gpt-oss-120b"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_timeout_seconds: float = Field(30, gt=0)
    chat_context_chars: int = Field(14000, ge=2000)         # budget for case/document text per question
    chat_rate_per_5min: int = Field(20, ge=1)               # questions per user per 5 minutes

    @property
    def conninfo(self) -> str:
        from psycopg.conninfo import make_conninfo
        return make_conninfo(host=self.db_host, port=self.db_port, dbname=self.postgres_db,
                             user=self.app_db_user, password=self.app_db_password.get_secret_value(),
                             application_name="legal-cms-api")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.app_db_user == "postgres":
        raise RuntimeError("The API must connect as app_api, never as the database owner")
    if len(s.jwt_secret.get_secret_value()) < 32:
        raise RuntimeError("JWT_SECRET must be set to at least 32 characters in .env")
    return s
