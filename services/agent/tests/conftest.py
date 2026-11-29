"""Shared fixtures. Unit tests need no database, vector store or network: infrastructure
is replaced by small fakes, and the real YAML configuration is used."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from invoice_auditor.container import set_container
from invoice_auditor.domain.config import ConfigStore

CONFIG_DIR = Path(__file__).resolve().parents[1] / "configs"
SAMPLES_DIR = Path(__file__).resolve().parents[3] / "data" / "samples"


@pytest.fixture(scope="session")
def config() -> ConfigStore:
    return ConfigStore(CONFIG_DIR)


@pytest.fixture
def fake_container(config):
    container = SimpleNamespace(
        config=config,
        settings=SimpleNamespace(rag_pass_threshold=0.7, rag_max_retries=3, rag_top_k=8, rag_context_chunks=4),
    )
    set_container(container)
    yield container
    set_container(None)
