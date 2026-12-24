"""Settings, read from the environment or from .env."""

from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    # hide_input_in_errors: a mistake in .env must not print the password.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    environment: Literal["development", "production"] = "development"
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "akuclass"
    db_user: str = "postgres"
    db_password: SecretStr
    web_origins: str = "http://localhost:5173"

    @field_validator("web_origins")
    @classmethod
    def exact_addresses_only(cls, value: str) -> str:
        for origin in filter(None, (o.strip() for o in value.split(","))):
            parts = urlsplit(origin)
            if "*" in origin or parts.scheme not in ("http", "https") or origin != f"{parts.scheme}://{parts.netloc}":
                raise ValueError("Each address must look like https://app.example.com: no *, no path, no / at the end.")
        return value

    @property
    def allowed_origins(self) -> list[str]:
        return [o.strip() for o in self.web_origins.split(",") if o.strip()]

    @property
    def database_url(self) -> URL:
        # Built from parts, so a password may contain any character.
        return URL.create(
            "postgresql+psycopg",
            username=self.db_user,
            password=self.db_password.get_secret_value(),
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
