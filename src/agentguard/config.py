"""Read environment settings without exposing credentials or invalid values."""

from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

import os
import re

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator


class ConfigurationError(Exception):
    """The value is deliberately omitted from configuration errors."""


class Settings(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True, frozen=True)

    groq_api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)
    groq_free_plan_confirmed: bool = False
    loopback_hosts_only: bool = False
    ollama_url: str = "http://127.0.0.1:11434"
    db_path: Path = Path(".agentguard/traces.sqlite3")
    request_timeout_seconds: float = Field(default=30, gt=0, le=120, allow_inf_nan=False)
    queue_timeout_seconds: float = Field(default=3, gt=0, le=30, allow_inf_nan=False)
    groq_concurrency: int = Field(default=1, ge=1, le=4)
    ollama_concurrency: int = Field(default=1, ge=1, le=4)
    groq_rpm: int = Field(default=20, ge=1, le=30)
    groq_rpd: int = Field(default=800, ge=1, le=1000)
    groq_tpm: int = Field(default=6000, ge=1, le=8000)
    groq_tpd: int = Field(default=160_000, ge=1, le=200_000)

    @field_validator("groq_api_key")
    @classmethod
    def valid_credential(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,512}", value.get_secret_value()):
            raise ValueError("Invalid Groq credential format")
        return value

    @field_validator("ollama_url")
    @classmethod
    def loopback_url(cls, value: str) -> str:
        url = urlsplit(value)
        host = url.hostname or ""
        loopback = host == "localhost"
        if not loopback:
            try:
                loopback = ip_address(host).is_loopback
            except ValueError:
                loopback = False
        if (url.scheme != "http" or not loopback or url.username is not None or url.password is not None
                or url.path not in {"", "/"} or url.query or url.fragment or url.port == 0):
            raise ValueError("Ollama URL must be a loopback HTTP origin")
        return value.rstrip("/")

    @property
    def groq_enabled(self) -> bool:
        return self.groq_free_plan_confirmed and self.groq_api_key is not None and bool(self.groq_api_key.get_secret_value())


def load_settings(env_file: Path = Path(".env")) -> Settings:
    values = dotenv_values(env_file, interpolate=False) if env_file.is_file() else {}
    combined = values | os.environ
    raw = {}
    for field in Settings.model_fields:
        key = "GROQ_API_KEY" if field == "groq_api_key" else f"AGENTGUARD_{field.upper()}"
        if combined.get(key) not in (None, ""):
            raw[field] = combined[key]
    try:
        if key_file := combined.get("AGENTGUARD_GROQ_KEY_FILE"):
            if "groq_api_key" in raw:
                raise ConfigurationError("Configure a Groq key or key file, not both.")
            try:
                with Path(key_file).open("r", encoding="ascii") as handle:
                    value = handle.read(514).rstrip("\r\n")
                if not value or len(value) > 512:
                    raise ValueError
                raw["groq_api_key"] = value
            except (OSError, UnicodeError, ValueError):
                raise ConfigurationError("Cannot read the configured Groq key file.") from None
        return Settings.model_validate(raw)
    except ValidationError as error:
        fields = ", ".join(str(entry["loc"][0]) for entry in error.errors(include_input=False, include_context=False))
        raise ConfigurationError(f"Invalid AgentGuard settings: {fields}") from None
