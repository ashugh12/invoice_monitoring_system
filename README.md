# AI Invoice Auditor

Agentic, multilingual invoice auditing for a logistics client. Invoices arrive as PDF, Word or scanned images in English, Spanish, German or French. The system extracts them (OCR when needed), translates them to English, checks them against configurable rules and against the purchase order in the ERP, writes an audit report with a recommendation (approve, review or reject), and lets a human auditor decide, correct values and ask questions about any invoice.

The whole stack is six containers started with one command:

```bash
./scripts/bootstrap_env.sh        # once: creates env/*.env with generated secrets
docker compose up --build -d      # every time
```

Then open the dashboard at <http://localhost:8501>.

## What is inside

| Service | Image | Host port → container port | Role |
|---|---|---|---|
| `agent` | built from `services/agent` | 8000 → 8000 | LangGraph workflows, Google ADK agents (over A2A), MCP tool server, invoice monitor, RAG |
| `mock-erp` | built from `services/mock-erp` | 8001 → 8000 | FastAPI ERP: purchase orders, vendors, SKUs, read from PostgreSQL |
| `streamlit-ui` | built from `services/streamlit-ui` | 8501 → 8501 | Auditor dashboard: review queue, decisions, corrections, questions |
| `postgres` | `postgres:16` | 5432 → 5432 | System of record: audit trail, ERP data, LangGraph checkpoints |
| `qdrant` | `qdrant/qdrant:v1.20.0` | 6333 → 6333 | Vector index for RAG (rebuildable from PostgreSQL) |
| `redis` | `redis:7` | 6379 → 6379 | Disposable cache: LLM responses, translations, embeddings |
| `ollama` (optional, `compose.ollama.yaml`) | `ollama/ollama:0.20.0` | 11434 → 11434 | Open-source model server; by default Ollama runs on the host instead |

Inside the network, services call each other by service name and container port (`http://mock-erp:8000`, never `localhost:8001`). See [docs/architecture.md](docs/architecture.md) for the deployed architecture diagram and the data placement rules.

### How one invoice is processed

```
incoming folder → Invoice-Monitor (checksum, dedupe) → Extractor (text, tables, fields; OCR fallback)
  → Translation Agent [Google ADK, via A2A] → Invoice Data Validation (rules.yaml)
  → Business Validation (mock-erp HTTP API) → Reporting Agent [Google ADK, via A2A]
  → Indexing (Qdrant) → approve/reject automatically, or pause for a human decision
```

Every agent reaches its tools through MCP, every LLM call goes through one LiteLLM gateway to **open-source models** served by Ollama (Qwen2.5 7B Instruct for translation, reasoning and answers; BGE-M3 for multilingual embeddings), and every step is traced in Langfuse and counted in Prometheus metrics. Details: [docs/agents-and-workflows.md](docs/agents-and-workflows.md).

## Requirements

- Docker Engine 24+ with Docker Compose v2.24+ (`docker compose version`)
- About 4 GB of free disk for images; 4 GB RAM for the stack
- For the language models, one of:
  - **Ollama on your machine** (recommended on a Mac, it uses the Apple GPU): install from <https://ollama.com>, then `ollama pull qwen2.5:7b && ollama pull bge-m3` (about 6 GB download; 16 GB RAM recommended; use `qwen2.5:1.5b` on 8 GB machines)
  - **Ollama bundled in Compose** (Linux servers and lab VMs): nothing to install, add `-f compose.ollama.yaml` (see below)
  - **offline mode** (`mock`): no model at all, for CI and quick demos

## Open-source models

| Task | Model | License | Why |
|---|---|---|---|
| Translation, reasoning (validation notes, report summary), RAG answers, RAG-triad judge | Qwen2.5 7B Instruct (`qwen2.5:7b`) | Apache-2.0 | strong in Spanish, German and French; reliable JSON output, which Ollama enforces with constrained decoding |
| Embeddings for RAG | BGE-M3 (`bge-m3`) | MIT | multilingual (questions in English find Spanish or German text); 1024 dimensions |
| Scanned invoices | Tesseract OCR (eng, spa, deu, fra) | Apache-2.0 | deterministic text extraction before any model sees the document |

Models are served by [Ollama](https://ollama.com) (MIT) and called through LiteLLM, so changing a model is one line in `env/agent.env`. AWS Bedrock remains available as an optional alternative (`LLM_MODE=bedrock`) without code changes.

## Setup from a clean checkout

1. **Create the environment files** (each service gets only the secrets it needs):

   ```bash
   ./scripts/bootstrap_env.sh          # open-source models on Ollama (default)
   # or
   ./scripts/bootstrap_env.sh mock     # offline mode: deterministic fallbacks, no model needed
   ```

   This writes `env/postgres.env`, `env/agent.env`, `env/mock-erp.env` and `env/streamlit-ui.env` from the `*.env.example` templates, with random database passwords and service tokens that match across files. It never overwrites existing files. These files are git-ignored and must never be committed.

2. **Make the models available.** Either run Ollama on your machine:

   ```bash
   ollama pull qwen2.5:7b && ollama pull bge-m3     # Ollama app running (macOS/Windows), or `ollama serve`
   ```

   On Linux, a natively installed Ollama must listen on all interfaces so containers can reach it (`OLLAMA_HOST=0.0.0.0 ollama serve`). Or skip this step and use the bundled server in step 3.

   Optional, in `env/agent.env`: Langfuse keys for tracing (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`).

3. **Start everything**:

   ```bash
   docker compose up --build -d                                         # Ollama on the host
   # or, with the model server bundled (adds `ollama` and a one-shot model download):
   docker compose -f compose.yaml -f compose.ollama.yaml up --build -d
   docker compose ps                  # the six services become "healthy" (first model download takes a few minutes)
   ```

   If the agent cannot reach Ollama or a model is not pulled, it stops at start-up and its log says exactly which `ollama pull` command to run.

   PostgreSQL loads the roles, schemas and ERP data from `db/init/` automatically on first start.

4. **Process the sample invoices** and open the dashboard:

   ```bash
   cp data/samples/* data/incoming/   # or: make demo
   ```

   Open <http://localhost:8501>. Within a few seconds you will see three invoices waiting for a decision; one was approved and one rejected automatically, and the renamed duplicate was skipped.

### Configuration reference

| File | Used by | Holds |
|---|---|---|
| `env/postgres.env` | postgres | superuser password and the passwords of the three service roles |
| `env/agent.env` | agent | `agent_rw` password, A2A and API tokens, `LLM_MODE`, model server address and model ids, Langfuse keys (AWS keys only for the optional Bedrock mode) |
| `env/mock-erp.env` | mock-erp | `erp_ro` password (read-only on the `erp` schema) |
| `env/streamlit-ui.env` | streamlit-ui | `ui_ro` password (read-only on the `audit` schema), API token |
| `services/agent/configs/rules.yaml` | agent | required fields, tolerances, severity bands, recommendation policy |
| `services/agent/configs/agents.yaml` | agent | agent personas, frameworks and the MCP tools each agent may use |
| `services/agent/configs/prompts/*.yaml` | agent | versioned prompt templates |
| `services/agent/configs/guardrails.yaml` | agent | Responsible-AI rules: injection patterns, PII masking, file limits |
| `services/agent/configs/field_labels.yaml`, `glossary.yaml` | agent | multilingual labels for field parsing; offline fallback glossary |

The `configs` folder is mounted read-only into the agent, so rules and prompts can be changed without rebuilding; changes apply to the next invoice. Non-secret settings (service addresses, model ids) are in `compose.yaml`.

## Using the system

**Dashboard** (<http://localhost:8501>): *Needs decision* lists invoices waiting for a human; *Invoices* shows every audit with its line items, differences from the PO, original and translated text, history and downloadable reports (HTML, JSON, CSV). From an invoice you can record a decision or correct a value; a correction is stored alongside the original reading and the invoice is re-checked immediately. *Ask about invoices* answers questions with sources. Enter your name in the sidebar first; it is recorded with every decision.

**API** (<http://localhost:8000/docs>):

| Method and path | Purpose |
|---|---|
| `GET /health` | readiness of the agent and its dependencies |
| `GET /metrics` | Prometheus metrics |
| `GET /agents`, `GET /tools` | agent registry and MCP tool discovery |
| `POST /invoices/upload` | add a file to the incoming folder |
| `POST /invoices/{id}/review` | approve or reject an invoice that is awaiting review |
| `POST /invoices/{id}/corrections` | correct fields, then revalidate |
| `POST /invoices/{id}/retry` | re-run a failed invoice |
| `POST /rag/query` | ask a question (structured questions answered by SQL, others by agentic RAG) |
| `POST /rag/reindex` | rebuild the vector index from PostgreSQL |
| `/mcp` | MCP server (streamable HTTP) for external MCP clients |
| `/a2a/translation/`, `/a2a/reporting/` | A2A endpoints of the ADK agents (agent cards at `.well-known/agent-card.json`) |

Write endpoints require the `X-API-Key` header (`AGENT_API_TOKEN` from `env/agent.env`).

## Verification

`scripts/verify_stack.sh` runs the six checks from the brief and prints PASS/FAIL for each assertion:

```bash
./scripts/verify_stack.sh all     # 1, 2, 3, 5, 6, then 4 (4 deletes all data, so it runs last)
./scripts/verify_stack.sh 3       # one check
```

| Check | What it proves |
|---|---|
| 1 Single-command startup | `down -v` then `up --build -d`; all six services healthy |
| 2 End-to-end processing | PDF, DOCX and scanned PNG extracted, translated, validated against mock-erp over HTTP, reports in PostgreSQL and on disk, duplicate skipped |
| 3 Persistence | after `down` + `up`: same audit rows, same vectors, nothing reprocessed, RAG still answers |
| 4 Deliberate data loss | after `down -v` + `up`: audit trail and vector index are empty; the `-v` flag removed the named volumes |
| 5 No secrets in images | `docker history --no-trunc` and image config contain none of the generated secrets; images run as non-root |
| 6 Service-name resolution | `getent hosts` resolves postgres, qdrant, mock-erp, redis from the agent; the agent cannot read `erp` tables directly |

Manual equivalents and expected output are in [docs/operations.md](docs/operations.md).

## Development

```bash
make test        # unit tests of all three services (no Docker needed)
make lint        # ruff
make logs s=agent
make help        # all targets
```

```
.
├── compose.yaml, compose.prod.yaml     # the stack; production override for CD
├── db/init/                            # roles, schemas, ERP schema + seed, audit schema, grants
├── env/*.env.example                   # per-service environment templates
├── data/samples/                       # multilingual sample invoices (+ a duplicate)
├── scripts/                            # bootstrap_env.sh, verify_stack.sh, generate_sample_invoices.py
├── services/
│   ├── agent/                          # Dockerfile, configs/, invoice_auditor/, tests/
│   ├── mock-erp/                       # Dockerfile, mock_erp/, tests/
│   └── streamlit-ui/                   # Dockerfile, dashboard/, tests/
├── .github/workflows/                  # ci.yml, cd.yml
└── docs/                               # architecture, agents and workflows, operations, design decisions
```

### CI/CD

- **CI** (`.github/workflows/ci.yml`, every push and pull request): Ruff, hadolint, ShellCheck and compose validation; gitleaks secret scan; unit tests per service; then builds the images and runs `verify_stack.sh all` against the real Docker stack in offline mode, with a Trivy vulnerability report. A nightly job runs the stack with the bundled Ollama server and real open-source models (`qwen2.5:1.5b` on the CPU runner) and asserts that translations and summaries came from the model.
- **CD** (`.github/workflows/cd.yml`, on tags `v*.*.*`): publishes the three images to GitHub Container Registry with SBOM and provenance, then, after manual approval on the `production` environment, deploys to the lab host over SSH using `compose.prod.yaml` and checks `/health`. Required repository secrets: `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`, `GHCR_READ_TOKEN`. Secrets for the application stay in `env/*.env` on the host.

## Documentation

- [docs/architecture.md](docs/architecture.md): deployed architecture, data architecture, service addresses, durability
- [docs/agents-and-workflows.md](docs/agents-and-workflows.md): agents, tools, state definition, prompts, RAG, human-in-the-loop, Responsible AI
- [docs/operations.md](docs/operations.md): observability, verification, troubleshooting, scaling
- [docs/design-decisions.md](docs/design-decisions.md): the trade-offs the brief asks you to be able to explain
- [docs/requirements-traceability.md](docs/requirements-traceability.md): every requirement in the brief and where it is implemented

## Limitations

- The live mailbox is designed but not implemented (as the brief allows): files are read from the mounted `data/incoming` folder.
- One agent replica owns the folder watcher. Checksum claiming is atomic, so extra replicas would not double-process, but the folder itself should become object storage with event notifications before scaling out.
- Offline mode (`LLM_MODE=mock`) exercises the full pipeline without a model, but translations come from a glossary and answers are extractive; use the Ollama models for real quality.
- A 7B model on a laptop CPU is slow (tens of seconds per call). Run Ollama natively on a Mac (GPU), use a GPU host, or use `qwen2.5:1.5b` for speed at some cost in translation quality.
