"""Typed runtime configuration for the agent service.

Non-secret values (service addresses, model ids) are set in compose.yaml; secrets arrive
through env/agent.env at run time. Nothing here has a secret default.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    # service
    app_env: str = "development"
    log_level: str = "INFO"
    service_name: str = "agent"
    public_base_url: str = "http://agent:8000"  # how peers (and A2A clients) reach this service

    # postgres (role agent_rw)
    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_db: str = "invoice_auditor"
    agent_db_user: str = "agent_rw"
    agent_db_password: SecretStr
    db_pool_max_size: int = 10

    # other services, addressed by compose service name and container port
    qdrant_url: str = "http://qdrant:6333"
    qdrant_collection: str = "invoice_chunks"
    redis_url: str = "redis://redis:6379/0"
    mock_erp_url: str = "http://mock-erp:8000"
    dependency_timeout_seconds: float = 5.0

    # shared secrets
    a2a_shared_token: SecretStr
    agent_api_token: SecretStr | None = None

    # files
    incoming_dir: Path = Path("/data/incoming")
    archive_dir: Path = Path("/data/files/archive")
    reports_dir: Path = Path("/data/files/reports")
    config_dir: Path = Path("/app/configs")
    ocr_languages: str = "eng+spa+deu+fra"
    ocr_dpi: int = 300

    # invoice monitor
    monitor_enabled: bool = True
    monitor_poll_seconds: float = 5.0
    file_settle_seconds: float = 2.0
    max_concurrent_invoices: int = 2

    # LLM gateway (LiteLLM in-process). Default: open-source models served by Ollama.
    #   ollama  - open-source models on an Ollama server (default; no per-token cost)
    #   bedrock - AWS Bedrock (optional paid alternative; needs AWS credentials)
    #   mock    - deterministic offline fallbacks, no model at all (CI)
    llm_mode: Literal["ollama", "bedrock", "mock"] = "ollama"
    llm_api_base: str | None = "http://host.docker.internal:11434"  # Ollama server
    model_reasoning: str = "ollama_chat/qwen2.5:7b"  # Qwen2.5 7B Instruct, Apache-2.0
    model_rag: str = "ollama_chat/qwen2.5:7b"
    model_translation: str = "ollama_chat/qwen2.5:7b"
    embedding_model: str = "ollama/bge-m3"  # BGE-M3, MIT, multilingual, 1024 dimensions
    embedding_dim: int = 1024
    llm_timeout_seconds: float = 180.0  # local CPU inference can be slow
    llm_num_retries: int = 2
    llm_cache_ttl_seconds: int = 86_400
    translation_cache_ttl_seconds: int = 604_800
    embedding_cache_ttl_seconds: int = 604_800

    # observability
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str | None = None

    # RAG
    rag_top_k: int = 8
    rag_context_chunks: int = 4
    rag_pass_threshold: float = 0.7
    rag_max_retries: int = 3
    rag_chunk_chars: int = 900
    rag_chunk_overlap: int = 120

    @property
    def database_dsn(self) -> str:
        return (
            f"host={self.postgres_host} port={self.postgres_port} dbname={self.postgres_db} "
            f"user={self.agent_db_user} password={self.agent_db_password.get_secret_value()} "
            f"connect_timeout={int(self.dependency_timeout_seconds)} application_name=agent"
        )

    @property
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_public_key and self.langfuse_secret_key)

    @property
    def llm_live(self) -> bool:
        return self.llm_mode != "mock"

    def provider_kwargs(self) -> dict[str, str]:
        """Extra LiteLLM arguments for the configured provider (the Ollama server address)."""
        return {"api_base": self.llm_api_base.rstrip("/")} if self.llm_mode == "ollama" and self.llm_api_base else {}

    def ollama_models(self) -> set[str]:
        """Model names that must be pulled on the Ollama server, without the LiteLLM prefix."""
        names = {self.model_reasoning, self.model_rag, self.model_translation, self.embedding_model}
        return {n.split("/", 1)[1] for n in names if n.startswith(("ollama/", "ollama_chat/"))}

    def model_for(self, role: str) -> str:
        return {
            "reasoning": self.model_reasoning,
            "rag": self.model_rag,
            "translation": self.model_translation,
        }[role]


@lru_cache
def get_settings() -> Settings:
    return Settings()
