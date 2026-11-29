# Operations

## Observability

**Tracing (Langfuse).** Set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_HOST` in `env/agent.env` (Langfuse Cloud or a self-hosted instance). Without keys tracing is disabled and every hook is a no-op. Each invoice run is one trace (session = invoice id) containing typed observations:

| Observation type | Created for |
|---|---|
| `chain` | the workflow run (`invoice-audit`, `invoice-revalidation`, `invoice-review-decision`, `rag-query`) |
| `agent` | every LangGraph agent node and every A2A call to an ADK agent |
| `tool` | every MCP tool invocation |
| `generation` | every LLM call: model, prompt version, tokens, latency, cache hit or fallback reason |
| `embedding`, `retriever`, `evaluator` | embeddings, Qdrant search, RAG-triad evaluation |
| scores | `answer_relevance`, `context_relevance`, `groundedness`, `rag_overall` on RAG traces |

Trace payloads pass through the PII masker and are truncated to 4,000 characters per string. The trace id is stored in `audit.invoice_audit.trace_id`, linking the business record to its trace.

**Metrics (Prometheus).** `GET http://localhost:8000/metrics` exposes:
`invoice_files_detected_total{outcome}`, `invoices_completed_total{outcome}`, `invoice_workflow_seconds`, `agent_step_seconds{agent,status}`, `mcp_tool_calls_total{tool,status}`, `a2a_calls_total{agent,status}`, `llm_calls_total{prompt,source}` (source = llm, cache, fallback, error), `llm_call_seconds`, `llm_tokens_total{model,kind}`, `rag_queries_total{route,passed}`, `rag_attempts`, `guardrail_events_total{guardrail,action}`.

**Logs.** All services log JSON lines to stdout (never to files in the container), with `invoice_id` and `agent` fields on every agent log line: `docker compose logs -f agent | jq -r '.message'`.

**Audit trail per run.** The `agent_steps` of each run (agent, framework, transport, status, duration) are returned by the API and visible in the dashboard history.

## Running the verification checks by hand

```bash
# Check 1: single-command startup
docker compose down -v
docker compose up --build -d
docker compose ps                     # STATUS shows (healthy) for all six

# Check 2: end-to-end processing
cp data/samples/* data/incoming/
docker compose exec postgres psql -U postgres -d invoice_auditor \
  -c "SELECT invoice_number, extraction_method, source_language, recommendation, processing_status FROM audit.invoice_audit"
docker compose logs mock-erp | grep "GET /po/"

# Check 3: persistence (volumes kept)
docker compose down
docker compose up -d
curl -s -X POST localhost:8000/rag/query -H 'content-type: application/json' \
  -d '{"question": "Why was invoice RE-2026-7781 rejected?"}'

# Check 4: deliberate data loss (volumes deleted by -v)
docker compose down -v
docker compose up -d

# Check 5: no secrets in images
docker history ai-invoice-auditor/agent:1.0.0 --no-trunc

# Check 6: service-name resolution
docker compose exec agent getent hosts postgres qdrant mock-erp redis
```

Note: `docker compose config` prints the resolved configuration including values read from `env/*.env`; that is local output and is expected. What matters is that no secret is in `compose.yaml`, any Dockerfile or any image layer (check 5).

## Troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| `env file env/agent.env not found` | setup step skipped | `./scripts/bootstrap_env.sh` |
| postgres healthy, but roles missing / auth failures | the volume was initialised before env files were (re)generated; init scripts only run on an empty volume | `docker compose down -v` then `up` (or recreate the roles by hand) |
| agent exits with `postgres unreachable` / `qdrant unreachable` / `mock-erp unreachable` | a dependency is not ready or misconfigured; the agent fails fast by design | `docker compose logs <dependency>`; `docker compose exec agent env` |
| agent restarts in a loop then stops | `restart: on-failure:5` gave up after five failures | read the first error in `docker compose logs agent`; a restart policy cannot fix a configuration error |
| invoices stay in `data/incoming` | the folder is not writable by the container user (uid 10001) | `chmod 0777 data/incoming` (done by the bootstrap script); invoices are still processed, just not moved |
| agent exits with `Ollama is not reachable at http://host.docker.internal:11434` | Ollama is not running on the host, or (Linux) listens only on 127.0.0.1 | start the Ollama app, or `OLLAMA_HOST=0.0.0.0 ollama serve` on Linux; or use `-f compose.ollama.yaml` |
| agent exits with `these models are not pulled: ...` | the model ids in `env/agent.env` are not downloaded | run the `ollama pull ...` command printed in the log |
| `ollama-models` service exits with an error | no internet access to the Ollama registry, or not enough disk | check `docker compose logs ollama-models`; free disk (about 6 GB for both models) |
| invoices take minutes each | 7B model on CPU (e.g. Docker on a Mac cannot use the GPU) | run Ollama natively on the Mac, use a GPU host, or switch to `qwen2.5:1.5b` |
| answers say "translated with glossary fallback" | `LLM_MODE=mock`, or model calls failing | check `LLM_MODE` and the model server; see `llm_calls_total{source="error"}` |
| embedding dimension mismatch after switching modes | the collection was built with another model | handled automatically: the collection is recreated and rebuilt from PostgreSQL |
| connection refused to `localhost:8001` from a container | host port used inside the network | use `http://mock-erp:8000` |

Diagnostic commands: `docker compose ps`, `docker compose logs -f <service>`, `docker compose exec <service> env`, `docker compose exec agent getent hosts postgres`, `docker compose config`, `docker history <image> --no-trunc`, `docker system df`.

## Scaling

| Service | Horizontal scaling | Why |
|---|---|---|
| streamlit-ui | yes | stateless; sessions are per browser (use sticky sessions behind a load balancer) |
| mock-erp | yes | stateless, read-only queries |
| agent (API, RAG) | yes, with one change | API and RAG are stateless; workflows resume from PostgreSQL checkpoints on any replica |
| agent (folder monitor) | one owner | checksum claiming is atomic, so duplicates are impossible, but watching one folder from many replicas wastes work; in production use S3 event notifications into a queue that replicas consume |
| postgres | vertically, plus read replicas | single primary is the system of record |
| qdrant | yes (distributed mode) | the index is derived, so it can also be sharded or rebuilt |
| redis | not needed | a cache; losing it only costs latency |
