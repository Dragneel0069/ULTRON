"""Typed runtime configuration using pydantic-settings and YAML loaders."""

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from ultron_common.enums import OperatingMode
from ultron_common.errors import ConfigurationError
from ultron_common.time_utils import DEFAULT_DISPLAY_TIMEZONE, resolve_zone


class UltronSettings(BaseSettings):
    """Central configuration for ULTRON Core, Lab, and API."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    ultron_env: str = Field(default="development", alias="ULTRON_ENV")
    ultron_mode: OperatingMode = Field(default=OperatingMode.PAPER, alias="ULTRON_MODE")
    enable_live_automatic: bool = Field(default=False, alias="ULTRON_ENABLE_LIVE_AUTOMATIC")
    display_timezone: str = Field(default=DEFAULT_DISPLAY_TIMEZONE, alias="ULTRON_DISPLAY_TIMEZONE")
    account_currency: str = Field(default="USD", alias="ULTRON_ACCOUNT_CURRENCY")

    core_database_url: str = Field(
        default="sqlite:///data/ultron_core.db", alias="CORE_DATABASE_URL"
    )
    lab_database_url: str = Field(
        default="sqlite:///data/ultron_lab.db", alias="LAB_DATABASE_URL"
    )
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
    cache_backend: str = Field(default="memory", alias="ULTRON_CACHE_BACKEND")

    jwt_secret: str = Field(
        default="CHANGE_ME_DEV_ONLY_ULTRON_SESSION_KEY_32B", alias="ULTRON_JWT_SECRET"
    )
    jwt_ttl_minutes: int = Field(default=480, alias="ULTRON_JWT_TTL_MINUTES", ge=5, le=10080)
    cors_origins: str = Field(
        default="http://localhost:5173,http://localhost:5174,http://127.0.0.1:5173,http://127.0.0.1:5174",
        alias="ULTRON_CORS_ORIGINS",
    )

    llm_provider: str = Field(default="mock", alias="ULTRON_LLM_PROVIDER")
    llm_api_key: str = Field(default="", alias="ULTRON_LLM_API_KEY")
    llm_model: str = Field(default="deterministic-mock-v1", alias="ULTRON_LLM_MODEL")
    llm_max_tokens_per_run: int = Field(default=16000, alias="ULTRON_LLM_MAX_TOKENS_PER_RUN", ge=100)
    llm_daily_budget_usd: float = Field(default=5.0, alias="ULTRON_LLM_DAILY_BUDGET_USD", ge=0.0)

    @field_validator("display_timezone")
    @classmethod
    def _validate_tz(cls, value: str) -> str:
        resolve_zone(value)
        return value

    @field_validator("account_currency")
    @classmethod
    def _validate_account_ccy(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) != 3 or not cleaned.isalpha():
            raise ValueError(f"Invalid ISO-4217 account currency: {value}")
        return cleaned

    @model_validator(mode="after")
    def _validate_production_secrets(self) -> "UltronSettings":
        if self.ultron_env.strip().lower() == "production":
            secret = self.jwt_secret.strip()
            if not secret or secret.upper().startswith("CHANGE_ME") or len(secret) < 32:
                raise ValueError(
                    "ULTRON_JWT_SECRET must be set to a strong non-placeholder secret (>=32 chars) in production"
                )
        return self

    def parsed_cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


def load_yaml_config(path: str | Path) -> dict[str, Any]:
    """Load a YAML configuration file safely and return a dictionary."""
    file_path = Path(path)
    if not file_path.exists():
        raise ConfigurationError(f"Configuration file not found: {file_path}")
    with file_path.open("r", encoding="utf-8") as handle:
        loaded = yaml.safe_load(handle)
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise ConfigurationError(f"Expected YAML mapping at root of {file_path}")
    return loaded


@lru_cache(maxsize=1)
def get_settings() -> UltronSettings:
    """Return cached UltronSettings instance."""
    return UltronSettings()
