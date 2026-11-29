"""Dashboard configuration. The dashboard reads the audit schema with a read-only role and
sends every change to the agent service, which is the only writer of application data."""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_db: str = "invoice_auditor"
    ui_db_user: str = "ui_ro"
    ui_db_password: SecretStr
    agent_url: str = "http://agent:8000"  # service name + container port, never localhost
    agent_api_token: SecretStr | None = None
    request_timeout_seconds: float = 180.0

    @property
    def database_dsn(self) -> str:
        return (f"host={self.postgres_host} port={self.postgres_port} dbname={self.postgres_db} "
                f"user={self.ui_db_user} password={self.ui_db_password.get_secret_value()} "
                f"connect_timeout=5 application_name=streamlit-ui")


@lru_cache
def get_settings() -> Settings:
    return Settings()
