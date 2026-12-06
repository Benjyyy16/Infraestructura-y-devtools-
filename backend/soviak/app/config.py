from functools import lru_cache
from typing import Annotated

from pydantic import AliasChoices, BeforeValidator, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

OptionalNonEmptyStr = Annotated[
    str | None,
    BeforeValidator(lambda value: None if value == "" else value),
]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SOVIAK_", env_file=".env", extra="ignore")

    environment: str = Field(default="local", min_length=1)
    database_url: str = Field(
        default="postgresql+psycopg://soviak:soviak@localhost:5432/soviak", min_length=1
    )
    log_level: str = Field(default="INFO", pattern=r"^(DEBUG|INFO|WARNING|ERROR|CRITICAL)$")
    readiness_strict: bool = True
    auth_provider: str = Field(default="firebase", pattern=r"^(firebase|disabled)$")
    firebase_project_id: OptionalNonEmptyStr = Field(default=None, min_length=1, max_length=200)
    firebase_check_revoked: bool = True
    cors_allowed_origins: str = "http://localhost:3000"
    provider_mode: str = Field(
        default="deterministic_only",
        pattern=r"^(local_only|cloud_allowed|specific_provider|hybrid|deterministic_only)$",
    )
    provider_timeout_seconds: float = Field(default=15.0, ge=1, le=120)
    provider_max_retries: int = Field(default=1, ge=0, le=3)
    provider_max_requests: int = Field(default=20, ge=1, le=1000)
    provider_max_input_chars: int = Field(default=12_000, ge=100, le=100_000)
    velum_enabled: bool = False
    velum_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("SOVIAK_VELUM_API_KEY", "VELUM_API_KEY"),
    )
    velum_base_url: str = "https://inkling.velum.sh/v1"
    velum_model: str = "inkling-2-mini"
    mistral_enabled: bool = False
    mistral_api_key: SecretStr | None = None
    mistral_base_url: str = "https://api.mistral.ai/v1"
    mistral_model: str = "ministral-3b-2512"
    firecrawl_enabled: bool = False
    firecrawl_api_key: SecretStr | None = None
    firecrawl_base_url: str = "https://api.firecrawl.dev/v2"
    firecrawl_max_credits_per_run: int = Field(default=10, ge=1, le=5000)
    firecrawl_allowed_domains: str = (
        "nvd.nist.gov,osv.dev,github.com,cisa.gov,docs.github.com,pypi.org,npmjs.com"
    )
    elevenlabs_enabled: bool = False
    elevenlabs_api_key: SecretStr | None = None
    elevenlabs_voice_id: str | None = Field(default=None, max_length=100)
    elevenlabs_model: str = "eleven_multilingual_v2"
    elevenlabs_max_chars: int = Field(default=500, ge=1, le=5000)
    local_llm_enabled: bool = False
    local_llm_base_url: str | None = None
    local_llm_model: str | None = None
    local_llm_api_key: SecretStr | None = None
    wispr_flow_enabled: bool = False
    wispr_flow_mcp_url: str = "https://api.wisprflow.ai/connect/mcp"
    croma_enabled: bool = False
    croma_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("SOVIAK_CROMA_API_KEY", "CROMA_API_KEY"),
    )
    croma_base_url: str = "https://api.croma.run"
    whatsapp_enabled: bool = False
    twilio_account_sid: OptionalNonEmptyStr = Field(default=None, max_length=100)
    twilio_auth_token: SecretStr | None = None
    twilio_whatsapp_from: OptionalNonEmptyStr = Field(default=None, max_length=40)
    openai_stt_enabled: bool = False
    openai_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("SOVIAK_OPENAI_API_KEY", "OPENAI_API_KEY"),
    )
    openai_stt_base_url: str = "https://api.openai.com/v1"
    openai_stt_model: str = "whisper-1"


@lru_cache
def get_settings() -> Settings:
    return Settings()
