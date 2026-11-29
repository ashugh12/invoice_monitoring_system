"""Runtime configuration. Credentials arrive from the environment, never from code."""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    log_level: str = "INFO"
    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_db: str = "invoice_auditor"
    erp_db_user: str = "erp_ro"
    erp_db_password: SecretStr
    db_pool_max_size: int = 10
    db_connect_timeout_seconds: int = 5

    @property
    def database_dsn(self) -> str:
        return (
            f"host={self.postgres_host} port={self.postgres_port} dbname={self.postgres_db} "
            f"user={self.erp_db_user} password={self.erp_db_password.get_secret_value()} "
            f"connect_timeout={self.db_connect_timeout_seconds} application_name=mock-erp"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
