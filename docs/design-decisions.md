# Design decisions and trade-offs

These are the questions the brief says you should be prepared to answer, with the reasoning behind each choice.

**Why a content checksum instead of the file name?** Vendors rename files and resend invoices. SHA-256 of the content is the only reliable answer to "has this invoice already been audited?". The checksum column is `UNIQUE` and the monitor claims files with `INSERT ... ON CONFLICT DO NOTHING`, which also makes concurrent watchers safe.

**Why store the raw extracted text?** OCR is slow and not perfectly repeatable. Keeping the text means the vector index can be rebuilt without touching a single file, revalidation after a correction never re-reads the document, and a disputed audit can be defended with exactly what the system read.

**Why PostgreSQL for the audit trail when LangGraph already checkpoints?** Checkpoints are serialized working memory for resuming a paused workflow; they can be pruned. The audit trail is the business record, queried with typed columns, indexes and joins, and never pruned.

**Why is mock-erp the only route to ERP data, and how is that enforced?** Bypassing the API would make the ERP service meaningless and couple the agent to another team's tables. It is enforced by grants: `agent_rw` has no privilege on the `erp` schema, `erp_ro` can only read `erp`, and `ui_ro` can only read `audit`.

**Why are human corrections INSERTs?** An audit trail that can be edited is not an audit trail. Corrections are appended to `human_feedback`; the effective value is an overlay; the original reading is kept. The agent role cannot update corrected values (column-level grant on `revalidated` only).

**Why is the recommendation rule-based rather than decided by the LLM?** It must be reproducible, explainable and resistant to manipulation by the document itself. The LLM explains the decision; an output guardrail rejects narratives that contradict it.

**Why LiteLLM in-process rather than as a gateway container?** It keeps the stack at the six services the brief specifies and removes a network hop. The cost: rate limits, budgets, model credentials and cost tracking are per agent process instead of central. In production LiteLLM would run as its own proxy service; only the model base URL in the gateway module changes. All LLM calls already go through one module (`infrastructure/llm_gateway.py`), including ADK's, through a custom ADK model adapter.

**Why are the ADK agents inside the agent container?** To keep six containers. They are still called over HTTP through their A2A agent cards, so moving one to its own container is a deployment change (its own `PUBLIC_BASE_URL`), not a code change.

**Why per-service env files instead of one `.env`?** Least privilege: the dashboard never receives the agent's database password or any model credentials; mock-erp only knows the read-only ERP password. The bootstrap script generates them consistently.

**Why does a restart policy not fix a mis-ordered start-up?** A restart policy only re-runs a container after it exits. If a service starts before its database is ready it fails, restarts, fails again, and can appear "Up" in `docker compose ps` while doing nothing. Ordering comes from `depends_on: condition: service_healthy` with health checks that test real readiness (for PostgreSQL: TCP readiness plus a query against the loaded ERP schema). The application services also fail fast with a clear message, and `on-failure:5` stops a crash loop instead of hiding it.

**Why a bind-mounted incoming folder, and what would production use?** It makes the demo simple: copy a file, watch it get audited. In production files would land in object storage (S3) via the mailbox adapter, with event notifications into a queue; the database would keep the object key. Object storage gives durability, lifecycle rules, encryption and access logs, and lets any agent replica process any file.

**Why Redis with no volume?** Everything in it is recomputable and has a TTL (LLM responses, translations, embeddings). Flushing it only makes the system slower. It runs with persistence off and an LRU memory cap.

**Why an offline LLM mode?** CI must run the real stack end to end on every pull request without downloading gigabytes of model weights, and the lab must keep working through a model-server outage. Every LLM use has a deterministic fallback that is clearly marked and given lower confidence, which routes affected invoices to human review.

**Why are structured questions answered with SQL?** "How many invoices were rejected?" has an exact answer in PostgreSQL; vector retrieval would approximate it. Only open-ended questions go through retrieval and generation, and the LLM never writes SQL.

**Why open-source models instead of a paid API?** The brief's technology stack calls for open-source text-generation and embedding models. Running them locally also means invoice data (vendor names, amounts, bank details) never leaves the client's infrastructure, there is no per-token cost when processing large batches, and the system works without a cloud account. The trade-off is quality and speed: a 7B model is weaker than large hosted models, so the design leans on it only where language understanding is needed (translation, explanations, answers), while every decision that matters is deterministic: field parsing, arithmetic, ERP comparison and the recommendation itself.

**Why these models?**

| Task | Model | Reason |
|---|---|---|
| Translation, reasoning, RAG generation, RAG judge | Qwen2.5 7B Instruct (Apache-2.0) | among the strongest open models at this size for Spanish, German and French; good at following JSON formats; permissive licence suitable for a commercial client (the 3B variant has a research-only licence, so it was not chosen) |
| Embeddings | BGE-M3 (MIT) | multilingual retrieval, so an English question finds the German or Spanish original; 1024 dimensions, the same size as the previous index |
| Small-machine option | Qwen2.5 1.5B Instruct (Apache-2.0) | runs on 8 GB RAM and on CI runners; lower translation quality |
| OCR | Tesseract (Apache-2.0) | deterministic, fast, no GPU; a vision-language model could be added as a second opinion for poor scans |

One model for all generation tasks keeps memory use to a single loaded model.

**Why Ollama, and why on the host by default?** Ollama is an open-source model server with a simple HTTP API that LiteLLM supports natively, and it handles model download, quantisation and GPU use. Docker on macOS runs containers in a Linux VM without access to the Apple GPU, so a containerised model server on a Mac is CPU-only and several times slower; running Ollama natively and reaching it at `host.docker.internal` is much faster there. On Linux servers and lab VMs the bundled `compose.ollama.yaml` keeps the one-command start, adding a seventh container plus a one-shot model download that the agent waits for.

**Why do embeddings use Ollama's OpenAI-compatible endpoint?** LiteLLM 1.111's native Ollama embedding handler fails on an internal logging call. Ollama also serves `/v1/embeddings`, and LiteLLM's OpenAI provider is mature, so embeddings use that route; the vectors are identical and all model traffic still goes through LiteLLM. Chat calls use the native Ollama route, which supports grammar-constrained JSON output.

**What happens if the model server is down?** At start-up, an unreachable server or an unpulled model is a configuration error: the agent stops and logs the exact `ollama pull` command. At run time it is treated as an outage: every LLM use has a deterministic fallback, clearly marked and given lower confidence, so invoices keep flowing but are routed to human review.
