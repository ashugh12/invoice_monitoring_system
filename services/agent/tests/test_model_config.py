"""Open-source model configuration: provider arguments, embedding routing, start-up check."""

import pytest

from invoice_auditor.infrastructure import model_server
from invoice_auditor.infrastructure.embeddings import EmbeddingService
from invoice_auditor.settings import Settings


def settings(**overrides) -> Settings:
    return Settings(agent_db_password="x", a2a_shared_token="x", **overrides)


def test_defaults_are_open_source_models_on_ollama():
    s = settings()
    assert s.llm_mode == "ollama" and s.llm_live
    assert s.model_rag.startswith("ollama_chat/qwen2.5") and s.embedding_model == "ollama/bge-m3"
    assert s.ollama_models() == {"qwen2.5:7b", "bge-m3"}
    assert s.provider_kwargs() == {"api_base": "http://host.docker.internal:11434"}


def test_provider_arguments_per_mode():
    assert settings(llm_mode="mock").provider_kwargs() == {} and not settings(llm_mode="mock").llm_live
    bedrock = settings(llm_mode="bedrock", model_rag="bedrock/cohere.command-r-plus-v1:0")
    assert bedrock.provider_kwargs() == {}
    assert "cohere.command-r-plus-v1:0" not in bedrock.ollama_models()


def test_ollama_embeddings_use_the_openai_compatible_endpoint():
    service = EmbeddingService(settings(llm_api_base="http://ollama:11434/"), cache=None)
    model, extra = service._litellm_target("search_query")
    assert model == "openai/bge-m3"
    assert extra == {"api_base": "http://ollama:11434/v1", "api_key": "ollama"}


def test_offline_mode_uses_hashed_embeddings():
    service = EmbeddingService(settings(llm_mode="mock"), cache=None)
    assert service.model == "hashing-1024" and len(service.embed_query("road haulage")) == 1024


def test_startup_check_reports_missing_models_with_pull_command(monkeypatch):
    monkeypatch.setattr(model_server, "available_models", lambda *a, **k: {"bge-m3:latest"})
    with pytest.raises(model_server.ModelServerError) as exc:
        model_server.check_ollama("http://ollama:11434", {"qwen2.5:7b", "bge-m3"}, attempts=1, delay=0)
    assert "qwen2.5:7b" in str(exc.value) and "ollama pull" in str(exc.value)


def test_startup_check_accepts_untagged_names(monkeypatch):
    monkeypatch.setattr(model_server, "available_models", lambda *a, **k: {"qwen2.5:7b", "bge-m3:latest"})
    model_server.check_ollama("http://ollama:11434", {"qwen2.5:7b", "bge-m3"}, attempts=1, delay=0)
