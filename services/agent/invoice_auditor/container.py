"""Dependency container: builds and holds the infrastructure the agents and tools share.

Built once at start-up. Construction fails fast (with a clear log line) when PostgreSQL,
Qdrant or the mock ERP is unreachable, so the container never runs in a broken state.
Redis is optional at run time: without it the system is slower, not wrong.
"""

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from psycopg_pool import ConnectionPool

from invoice_auditor.domain.config import ConfigStore
from invoice_auditor.extraction.field_parser import FieldParser
from invoice_auditor.guardrails.content_policy import AnswerPolicy, QuestionPolicy
from invoice_auditor.guardrails.pii import PiiMasker
from invoice_auditor.guardrails.prompt_injection import PromptInjectionDetector
from invoice_auditor.infrastructure.audit_repository import AuditRepository
from invoice_auditor.infrastructure.cache import Cache
from invoice_auditor.infrastructure.database import create_app_pool, create_checkpoint_pool
from invoice_auditor.infrastructure.embeddings import EmbeddingService
from invoice_auditor.infrastructure.erp_client import ErpClient
from invoice_auditor.infrastructure.file_store import FileStore
from invoice_auditor.infrastructure.llm_gateway import LLMGateway
from invoice_auditor.infrastructure.model_server import ModelServerError, check_ollama
from invoice_auditor.infrastructure.prompt_library import PromptLibrary
from invoice_auditor.infrastructure.vector_store import VectorStore
from invoice_auditor.settings import Settings
from invoice_auditor.translation.glossary_translator import GlossaryTranslator

logger = logging.getLogger(__name__)


class DependencyError(RuntimeError):
    """A required dependency is unreachable at start-up."""


@dataclass
class Container:
    settings: Settings
    config: ConfigStore
    prompts: PromptLibrary
    cache: Cache
    gateway: LLMGateway
    embeddings: EmbeddingService
    vectors: VectorStore
    repo: AuditRepository
    erp: ErpClient
    files: FileStore
    app_pool: ConnectionPool | None = None
    checkpoint_pool: ConnectionPool | None = None
    _memo: dict[str, tuple[int, Any]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _derived(self, name: str, source: Any, factory: Callable[[Any], Any]) -> Any:
        """Rebuild a config-derived object only when its YAML changed (mtime cache)."""
        with self._lock:
            cached = self._memo.get(name)
            if cached and cached[0] == id(source):
                return cached[1]
            value = factory(source)
            self._memo[name] = (id(source), value)
            return value

    @property
    def field_parser(self) -> FieldParser:
        return self._derived("parser", self.config.field_labels, FieldParser)

    @property
    def glossary(self) -> GlossaryTranslator:
        return self._derived("glossary", self.config.glossary, GlossaryTranslator)

    @property
    def injection_detector(self) -> PromptInjectionDetector:
        cfg = self.config.guardrails
        return self._derived("injection", cfg, lambda c: PromptInjectionDetector(c["prompt_injection"]["patterns"]))

    @property
    def pii(self) -> PiiMasker:
        return self._derived("pii", self.config.guardrails, lambda c: PiiMasker.from_config(c.get("pii", {})))

    @property
    def question_policy(self) -> QuestionPolicy:
        return QuestionPolicy(self.config.guardrails, self.injection_detector)

    @property
    def answer_policy(self) -> AnswerPolicy:
        return AnswerPolicy(self.pii)

    def close(self) -> None:
        self.erp.close()
        for pool in (self.app_pool, self.checkpoint_pool):
            if pool is not None:
                pool.close()


_container: Container | None = None


def build_container(settings: Settings) -> Container:
    config = ConfigStore(settings.config_dir)
    timeout = settings.dependency_timeout_seconds * 3

    try:
        app_pool = create_app_pool(settings.database_dsn, max_size=settings.db_pool_max_size, timeout=timeout)
        checkpoint_pool = create_checkpoint_pool(settings.database_dsn, timeout=timeout)
    except Exception as exc:
        raise DependencyError(f"postgres unreachable at {settings.postgres_host}:{settings.postgres_port}: {exc}") from exc

    vectors = VectorStore(settings.qdrant_url, settings.qdrant_collection, settings.embedding_dim,
                          timeout=settings.dependency_timeout_seconds)
    if not vectors.ping():
        raise DependencyError(f"qdrant unreachable at {settings.qdrant_url}")

    erp = ErpClient(settings.mock_erp_url, timeout=settings.dependency_timeout_seconds)
    if not erp.health():
        raise DependencyError(f"mock-erp unreachable at {settings.mock_erp_url}")

    if settings.llm_mode == "ollama" and settings.ollama_models():
        try:
            check_ollama(settings.llm_api_base or "", settings.ollama_models())
        except ModelServerError as exc:
            raise DependencyError(str(exc)) from exc

    cache = Cache(settings.redis_url)
    if not cache.ping():
        logger.warning("redis unreachable at %s; running without cache (slower, still correct)", settings.redis_url)

    prompts = PromptLibrary(config)
    files = FileStore(settings.incoming_dir, settings.archive_dir, settings.reports_dir)
    files.ensure_dirs()
    return Container(
        settings=settings,
        config=config,
        prompts=prompts,
        cache=cache,
        gateway=LLMGateway(settings, prompts, cache),
        embeddings=EmbeddingService(settings, cache),
        vectors=vectors,
        repo=AuditRepository(app_pool),
        erp=erp,
        files=files,
        app_pool=app_pool,
        checkpoint_pool=checkpoint_pool,
    )


def set_container(container: Container) -> None:
    global _container
    _container = container


def get_container() -> Container:
    if _container is None:
        raise RuntimeError("container not initialised")
    return _container
