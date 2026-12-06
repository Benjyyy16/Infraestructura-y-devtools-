from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SOVIAK_", env_file=".env", extra="ignore")

    environment: str = Field(default="local", min_length=1)
    database_url: str = Field(
        default="postgresql+psycopg://soviak:soviak@localhost:5432/soviak", min_length=1
    )
    log_level: str = Field(default="INFO", pattern=r"^(DEBUG|INFO|WARNING|ERROR|CRITICAL)$")
    readiness_strict: bool = True
    auth_provider: str = Field(default="firebase", pattern=r"^(firebase|disabled)$")
    firebase_project_id: str | None = Field(default=None, min_length=1, max_length=200)
    firebase_check_revoked: bool = True
    cors_allowed_origins: str = "http://localhost:3000"


@lru_cache
def get_settings() -> Settings:
    return Settings()
