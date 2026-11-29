# Architecture

## Deployed stack

Six containers on one user-defined bridge network created by Compose (`ai-invoice-auditor-net`). Services resolve each other by service name; nothing uses an IP address or `localhost` to reach another container.

The language models are open source and served by Ollama, which sits where the brief's figure has AWS Bedrock: an external dependency reached by the agent only. By default Ollama runs on the host (`http://host.docker.internal:11434`; on a Mac this uses the Apple GPU, which containers cannot). `compose.ollama.yaml` adds it as a seventh container (`http://ollama:11434`) for Linux servers, lab VMs and CI.

```mermaid
flowchart LR
  browser([Auditor's browser]) -- "localhost:8501" --> ui
  ollama([Ollama model server<br/>Qwen2.5 7B, BGE-M3<br/>host, or bundled container]):::ext
  langfuse([Langfuse]):::ext

  subgraph net [Compose network: ai-invoice-auditor-net]
    ui[streamlit-ui<br/>8501]
    agent[agent<br/>8000<br/>LangGraph + ADK + MCP]
    erp[mock-erp<br/>8000]
    pg[(postgres<br/>5432<br/>volume: postgres-data)]
    qd[(qdrant<br/>6333<br/>volume: qdrant-data)]
    rd[(redis<br/>6379<br/>no volume)]
    files[/invoice-files volume<br/>+ data/incoming bind mount/]
  end

  ui -- "HTTP agent:8000 (writes)" --> agent
  ui -. "SQL, audit schema, read-only" .-> pg
  agent -- "HTTP mock-erp:8000" --> erp
  erp -. "SQL, erp schema, read-only" .-> pg
  agent -. "SQL, audit + langgraph schemas" .-> pg
  agent -. "vectors" .-> qd
  agent -. "cache" .-> rd
  agent -. "files" .-> files
  agent -. "LiteLLM (in-process)" .-> ollama
  agent -. "traces" .-> langfuse
  qd -. "rebuilt from" .-> pg
  classDef ext fill:#f3f6f9,stroke:#5b6b7a,stroke-dasharray: 4 3;
```

Solid arrows are requests expecting a response; dashed arrows are data reads/writes or calls to external APIs. Three properties of this picture are deliberate:

1. **The agent is the only writer of application data.** mock-erp reads the `erp` schema; streamlit-ui reads the `audit` schema and calls the agent for every change. Enforced by database grants, not just convention (see below).
2. **mock-erp is the only route to ERP data.** The `agent_rw` role has no privileges on the `erp` schema, so a direct query fails with `permission denied`. Verification check 6 proves it.
3. **Qdrant points back to PostgreSQL.** The vector index is derived from text already stored in PostgreSQL; losing the Qdrant volume means a rebuild (`POST /rag/reindex`, or automatic at start-up when the index is empty), not data loss.

### Ports

The left value is the host port (for your browser and tools), the right value is the container port (what other containers use).

| From | To | Address | Common mistake avoided |
|---|---|---|---|
| agent | postgres | `postgres:5432` | `localhost` would be the agent container itself |
| agent | qdrant | `http://qdrant:6333` | IPs from `docker inspect` change on restart |
| agent | redis | `redis://redis:6379/0` | host mappings do not apply between containers |
| agent | mock-erp | `http://mock-erp:8000` | 8001 is the host mapping, not the container port |
| agent | Ollama on the host | `http://host.docker.internal:11434` | `localhost` would be the agent container; on Linux the name is mapped with `extra_hosts: host-gateway` |
| agent | bundled Ollama | `http://ollama:11434` | set automatically by `compose.ollama.yaml` |
| agent | its own A2A agents | `http://agent:8000/a2a/...` | addressed like any remote agent, so they can be split out |
| streamlit-ui | agent | `http://agent:8000` | `localhost:8000` inside the UI container fails |
| browser | streamlit-ui | `http://localhost:8501` | service names do not resolve on the host |

## Data architecture

| Store | Holds | Survives `down` | Survives `down -v` |
|---|---|---|---|
| `data/incoming` (bind mount) | files waiting to be processed | yes | yes (host folder) |
| `invoice-files` volume | archived originals, report files (JSON/HTML/CSV) | yes | no |
| PostgreSQL (`postgres-data`) | audit trail, ERP master data, LangGraph checkpoints | yes | no |
| Qdrant (`qdrant-data`) | embeddings and chunk payloads | yes | no |
| Redis (no volume) | LLM, translation and embedding caches with TTLs | no, by design | no |
| `ollama-models` volume (bundled mode only) | downloaded model weights | yes | no (re-downloaded on next start) |

The Redis test from the brief: if the cache is flushed, nothing breaks, the system only gets slower. Agent state, audit records and the vector index fail that test, so none of them live in Redis.

### Where the invoice file goes

The binary never enters PostgreSQL. The monitor computes its SHA-256, claims it atomically (`INSERT ... ON CONFLICT (file_checksum) DO NOTHING`), and moves it from `data/incoming` to the `invoice-files` volume; the database stores the path and checksum. Everything read from the file is stored in three forms:

| Form | Column(s) | Why |
|---|---|---|
| Unstructured | `raw_extracted_text TEXT`, `translated_text TEXT` | OCR is never repeated; the index can be rebuilt; disputes are defended with what the system actually read |
| Structured | `invoice_number`, `invoice_date DATE`, `total_amount NUMERIC(14,2)`, ...; line items as rows in `invoice_line_items` | filtering, sorting, summing, joining invoice lines to PO lines |
| Variable extras | `extracted_raw JSONB` | vendor tax id, payment terms, customer name and other format-specific fields |

### PostgreSQL: one database, three schemas, three roles

| Schema | Owner / writer | Readers | Contents |
|---|---|---|---|
| `langgraph` | `agent_rw` (created by `PostgresSaver.setup()`) | agent | `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations` |
| `erp` | loaded by `db/init` | `erp_ro` (mock-erp) only | `vendors`, `purchase_orders`, `po_line_items`, `sku_master` |
| `audit` | `agent_rw` | `ui_ro` (read-only) | `invoice_audit`, `invoice_line_items`, `validation_runs`, `discrepancies`, `human_feedback`, `file_events`, view `v_latest_corrections` |

Audit-schema rules (all from `db/init/04_audit_schema.sql`):

- Line items are rows, joined by `invoice_id`, never an array or JSON blob.
- Money is `NUMERIC`; dates are `DATE`/`TIMESTAMPTZ`; Python uses `Decimal` end to end.
- A human correction is an `INSERT` into `human_feedback`. The agent role has column-level `UPDATE` only on `revalidated`, so corrected values cannot be overwritten, and no role can delete them. Effective values are computed as an overlay (`v_latest_corrections`).
- Every validation pass is kept (`validation_runs`, with the full JSON and HTML report), and `discrepancies` reference the run that found them.
- Every file the monitor sees is recorded: new files in `invoice_audit` (including unreadable ones, as `failed`), duplicates and rejections in `file_events`.

Why an audit schema when LangGraph already checkpoints everything: checkpoints are serialized working memory that lets a paused run resume; they cannot answer "every invoice from vendor V001 rejected last month". The audit trail is the business record, with typed columns and indexes, and is never pruned.

### Qdrant: a derived index

One collection, `invoice_chunks`, cosine distance, 1024 dimensions. Each point carries `invoice_id`, `invoice_number`, `chunk_text`, `source_type` (`invoice_fields`, `invoice_text`, `invoice_original`, `report`), `vendor`, `vendor_key`, `language`, `chunk_index` and `run_number`, with keyword indexes on the filterable fields. Point ids are deterministic (UUIDv5 of invoice, source and chunk), so re-indexing is idempotent.

## Live mailbox design (not implemented, per the brief)

An `Invoice-Watcher` mailbox adapter would poll IMAP (or subscribe to Microsoft Graph change notifications), save each attachment to the same incoming location (in production an S3 bucket with an event notification), and record the message id in `file_events`. Everything downstream of the folder stays unchanged because the monitor's contract is "a settled file appeared".
