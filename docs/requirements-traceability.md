# Requirements traceability

Every requirement in the capstone brief and where it is implemented. Paths are relative to `services/agent/invoice_auditor/` unless stated otherwise.

## Part I: agentic solution

| # | Requirement | Implementation |
|---|---|---|
| 1 | Monitor a mailbox (design only) | `agents/invoice_monitor_agent.py` watches the incoming folder; mailbox design in `docs/architecture.md` |
| 2 | Extract text, tables, key fields from any format and language | `mcp_tools/data_harvester.py`, `extraction/` (pdfplumber, python-docx, Tesseract OCR with eng/spa/deu/fra, PDF OCR fallback), `extraction/field_parser.py` + `configs/field_labels.yaml` |
| 3 | Translate to English | Translation Agent (`adk_agents/translation_agent.py`) + `mcp_tools/lang_bridge.py` (Qwen2.5 7B on Ollama, Redis cache, glossary fallback) |
| 4 | Validate against the ERP at line-item level (mocked) | `mcp_tools/business_validation.py` via `infrastructure/erp_client.py` → `services/mock-erp` |
| 5 | Report discrepancies, missing fields (dynamic rules), translation confidence | `mcp_tools/data_completeness_checker.py` + `configs/rules.yaml`; `mcp_tools/insight_reporter.py`; `reporting/` (JSON, HTML, CSV) |
| 6 | Question answering with vector RAG | `graph/rag_workflow.py`, `agents/rag/`, Qdrant |
| 7 | RAG agents: Indexing, Retrieval, Augmentation, Generation, Reflection | `agents/indexing_agent.py`, `agents/rag/{retrieval,augmentation,generation,reflection}_agent.py` |
| 8 | RAG tools: Vector-Indexer, Semantic-Retriever, Chunk-Ranker, Response-Synthesizer, RAG-Evaluator | `mcp_tools/{vector_indexer,semantic_retriever,chunk_ranker,response_synthesizer,rag_evaluator}.py` |
| 9 | LangGraph workflow with RAG, prompt engineering, human-in-the-loop | `graph/invoice_workflow.py` (interrupt/resume), `configs/prompts/`, `agents/human_review_agent.py` |
| 10 | Invoice agents: Monitor, Extractor, Translation, Data Validation, Business Validation, Reporting | `agents/*.py`, `adk_agents/*.py` |
| 11 | Invoice tools: Invoice-Watcher, Data Harvester, Lang-Bridge, DataCompletenessChecker, Business Validation, Insight Reporter | `mcp_tools/*.py` |
| 12 | Some agents in LangGraph, others in Google ADK | ADK: Translation and Reporting (`adk_agents/`); all others LangGraph |
| 13 | Agent-to-Agent protocol between frameworks | `a2a_protocol/` (agent cards, bearer-authenticated A2A 1.0 servers via ADK `to_a2a`, `a2a-sdk` client) |
| 14 | Responsible-AI guardrails | `guardrails/`, `configs/guardrails.yaml`, narrative consistency check in `adk_agents/reporting_agent.py`; see `docs/agents-and-workflows.md` |
| 15 | Observability with Langfuse | `observability/tracing.py` (typed observations, scores, masking), `observability/metrics.py` |
| stack | Open-source models: text generation, embeddings | Qwen2.5 7B Instruct (Apache-2.0) and BGE-M3 (MIT) served by Ollama (`settings.py`, `infrastructure/llm_gateway.py`, `infrastructure/embeddings.py`, `compose.ollama.yaml`); OCR by Tesseract. A multi-modal model is not used: Tesseract handles scans deterministically |
| arch | LLM gateway (LiteLLM), prompt templates, MCP tool discovery | `infrastructure/llm_gateway.py`, `infrastructure/prompt_library.py`, `mcp_tools/server.py` + `client.py` |
| deliverable | Design diagram, source, UI, sample data, reports, documentation | `docs/architecture.md`, `services/`, `services/streamlit-ui`, `data/samples` + `db/init/03_erp_seed_data.sql`, reports in `audit.validation_runs` and the `invoice-files` volume, `README.md` + `docs/` |

## Part II: containerized implementation

| Section | Requirement | Implementation |
|---|---|---|
| 3.1 | Watch mounted folder, route by type, checksum, skip known, record every file | `mcp_tools/invoice_watcher.py`, `guardrails/file_guard.py`, `agents/invoice_monitor_agent.py`, `audit.file_events` |
| 3.2 | PDF/DOCX/PNG, text first then OCR, language packs, fields and line items, store raw text | `extraction/`, agent `Dockerfile` (tesseract eng/spa/deu/fra, poppler), `audit.invoice_audit.raw_extracted_text` |
| 3.3 | Detect language, translate (brief: Bedrock; here open-source models per Part I, Bedrock still selectable with `LLM_MODE=bedrock`), confidence, cache | `translation/language_detection.py`, `mcp_tools/lang_bridge.py`, Redis `translation:*` keys |
| 3.4 | Completeness per rules.yaml, totals and tax; ERP via `mock-erp:8000` endpoints, tolerances, one row per mismatch | `mcp_tools/data_completeness_checker.py`, `mcp_tools/business_validation.py`, `audit.discrepancies` |
| 3.5 | JSON + HTML reports, summary, recommendation, outcome in PostgreSQL | `reporting/`, `audit.validation_runs`, `audit.invoice_audit.recommendation` |
| 3.6 | LangGraph RAG with filters; reflection > 0.7 else retry, max 3 | `graph/rag_workflow.py`, `agents/rag/reflection_agent.py::route_after_reflection` (tested) |
| 3.7 | Streamlit HITL in its own container: review, correct, ask, permanent feedback | `services/streamlit-ui/`, `POST /invoices/{id}/corrections` and `/review`, `audit.human_feedback` |
| 4 | Non-functional: performance, durability, security, reliability | caches + stored text; named volumes; per-service secrets, non-root images, grants; fail-fast start-up, health checks, fallbacks |
| 5 | Six containers, service-name addressing, LiteLLM in-process | `compose.yaml`, `docs/design-decisions.md` |
| 5.1 | Processing flow; structured questions via SQL | `graph/invoice_workflow.py`, `rag_core/sql_intents.py` |
| 6 | Data architecture: file on volume, three forms of data, three schemas, Qdrant payload, Redis keys | `db/init/`, `rag_core/chunking.py`, `infrastructure/vector_store.py`, `infrastructure/cache.py`, `docs/architecture.md` |
| 8.1 | Pinned base, layer order, .dockerignore, no secrets, foreground process, non-root, stdout logs, explicit tags | three `Dockerfile`s and `.dockerignore`s, `compose.yaml` image tags |
| 8.2 | Agent image: OCR packages, language packs, deps, < 1.5 GB, health endpoint on 8000 | `services/agent/Dockerfile`, `GET /health` |
| 8.3 | mock-erp on 8000 (host 8001), UI on 0.0.0.0:8501 | `services/mock-erp`, `services/streamlit-ui/.streamlit/config.toml` |
| 8.4 | One command, named volumes, health checks, healthy dependencies, env_file secrets, schema init, restart policies | `compose.yaml`, `db/init/` |
| 9 | Six verification checks | `scripts/verify_stack.sh`, CI `integration` job |
| 10 | Deliverables: Dockerfiles, .dockerignore, compose, audit schema, README, prompts and personas | all present; `db/init/04_audit_schema.sql`; `configs/agents.yaml` + `configs/prompts/` |

## Added beyond the brief

CI/CD (`.github/workflows/`), Dependabot, least-privilege database roles, A2A bearer authentication, an API key on write endpoints, crash recovery from checkpoints, an offline LLM mode for CI, Prometheus metrics, and unit tests for all three services.
