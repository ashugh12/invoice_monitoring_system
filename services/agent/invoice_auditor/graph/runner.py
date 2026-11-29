"""Executes the workflows: one Langfuse trace per run, checkpoints in PostgreSQL, resume
after human review, revalidation after corrections, and crash recovery at start-up."""

import logging
import time
from typing import Any

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command

from invoice_auditor.agents.invoice_monitor_agent import new_thread_id
from invoice_auditor.container import Container
from invoice_auditor.domain.enums import ProcessingStatus
from invoice_auditor.graph.invoice_workflow import build_processing_graph, build_revalidation_graph
from invoice_auditor.graph.rag_workflow import build_rag_graph
from invoice_auditor.observability import metrics, tracing

logger = logging.getLogger(__name__)


class WorkflowError(RuntimeError):
    pass


class WorkflowRunner:
    def __init__(self, container: Container) -> None:
        self.c = container
        self.checkpointer = PostgresSaver(container.checkpoint_pool)
        self.checkpointer.setup()  # creates checkpoint tables in the `langgraph` schema
        self.processing = build_processing_graph(self.checkpointer)
        self.revalidation = build_revalidation_graph(self.checkpointer)
        self.rag = build_rag_graph()

    def _graph_for(self, thread_id: str):
        return self.revalidation if thread_id.startswith("revalidate:") else self.processing

    @staticmethod
    def _config(thread_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": 40}

    # ------------------------------------------------------------------ invoices
    def process(self, invoice: dict[str, Any]) -> dict[str, Any]:
        state = {**invoice, "trigger": "initial", "status": "running"}
        return self._run(self.processing, state, invoice["thread_id"], name="invoice-audit",
                         tags=["invoice", invoice["file_type"]])

    def revalidate(self, invoice_id: str, feedback_ids: list[int]) -> dict[str, Any]:
        row = self.c.repo.get_invoice(invoice_id)
        if row is None:
            raise WorkflowError(f"invoice {invoice_id} not found")
        thread_id = new_thread_id("revalidate", invoice_id, self.c.repo.next_run_number(invoice_id))
        state = {"invoice_id": invoice_id, "thread_id": thread_id, "file_path": row["file_path"],
                 "file_name": row["file_name"], "file_type": row["file_type"], "checksum": row["file_checksum"],
                 "trigger": "human_correction", "status": "running", "applied_feedback_ids": feedback_ids}
        result = self._run(self.revalidation, state, thread_id, name="invoice-revalidation",
                           tags=["invoice", "revalidation"])
        if result.get("status") != "failed":
            self.c.repo.mark_feedback_revalidated(feedback_ids)
        return result

    def resume_review(self, invoice_id: str, decision: dict[str, Any]) -> dict[str, Any]:
        row = self.c.repo.get_invoice(invoice_id)
        if row is None or row["processing_status"] != ProcessingStatus.AWAITING_REVIEW.value:
            raise WorkflowError("invoice is not awaiting review")
        thread_id = row["thread_id"]
        graph = self._graph_for(thread_id)
        if not graph.get_state(self._config(thread_id)).next:
            raise WorkflowError("no paused workflow found for this invoice")
        return self._run(graph, Command(resume=decision), thread_id, name="invoice-review-decision",
                         tags=["invoice", "human-review"], invoice_id=invoice_id)

    def _run(self, graph: Any, payload: Any, thread_id: str, *, name: str, tags: list[str],
             invoice_id: str | None = None) -> dict[str, Any]:
        invoice_id = invoice_id or payload["invoice_id"]
        started = time.perf_counter()
        with tracing.workflow_trace(name, session_id=invoice_id, tags=tags,
                                    metadata={"thread_id": thread_id, "invoice_id": invoice_id}):
            if not isinstance(payload, Command):  # resuming a review keeps the awaiting_review status until done
                self.c.repo.set_status(invoice_id, ProcessingStatus.PROCESSING, thread_id=thread_id,
                                       trace_id=tracing.current_trace_id())
            try:
                result = graph.invoke(payload, self._config(thread_id))
            except Exception as exc:  # defensive: agents already convert their own errors
                logger.exception("workflow %s crashed", thread_id)
                self.c.repo.mark_failed(invoice_id, f"workflow error: {exc}")
                metrics.INVOICES_COMPLETED.labels(outcome="failed").inc()
                raise
        metrics.WORKFLOW_SECONDS.observe(time.perf_counter() - started)

        if result.get("__interrupt__"):
            self.c.repo.set_status(invoice_id, ProcessingStatus.AWAITING_REVIEW, thread_id=thread_id)
            metrics.INVOICES_COMPLETED.labels(outcome="awaiting_review").inc()
            status = "awaiting_review"
        else:
            status = result.get("status", "completed")
            outcome = "failed" if status == "failed" else (result.get("review", {}).get("decision")
                                                          or result.get("report", {}).get("recommendation", status))
            metrics.INVOICES_COMPLETED.labels(outcome=outcome).inc()
        logger.info("workflow %s finished: %s", thread_id, status)
        report = result.get("report") or {}
        return {"invoice_id": invoice_id, "thread_id": thread_id, "status": status,
                "recommendation": report.get("recommendation"), "run_number": result.get("run_number"),
                "agent_steps": result.get("agent_steps", []), "errors": result.get("errors", [])}

    def recover(self) -> int:
        """Resume runs interrupted by a crash or restart, from their last checkpoint."""
        recovered = 0
        for row in self.c.repo.invoices_in_status(ProcessingStatus.PROCESSING):
            thread_id = row["thread_id"]
            graph = self._graph_for(thread_id)
            snapshot = graph.get_state(self._config(thread_id))
            try:
                if snapshot.next:
                    logger.info("resuming %s from checkpoint at %s", thread_id, snapshot.next)
                    self._run(graph, None, thread_id, name="invoice-audit-recovery", tags=["recovery"],
                              invoice_id=str(row["invoice_id"]))
                elif not snapshot.values:
                    self.process({"invoice_id": str(row["invoice_id"]), "thread_id": thread_id,
                                  "file_path": row["file_path"], "file_name": row["file_name"],
                                  "file_type": row["file_type"], "checksum": row["file_checksum"]})
                recovered += 1
            except Exception:
                logger.exception("could not recover %s", thread_id)
        return recovered

    # ----------------------------------------------------------------------- RAG
    def ask(self, question: str, *, invoice_ids: list[str] | None = None, vendor: str | None = None,
            session_id: str = "dashboard") -> dict[str, Any]:
        with tracing.workflow_trace("rag-query", session_id=session_id, tags=["rag"],
                                    metadata={"scope": ",".join(invoice_ids or []) or "all"}):
            result = self.rag.invoke({"question": question, "invoice_ids": invoice_ids or [], "vendor": vendor,
                                      "status": "running"}, {"recursion_limit": 60})
            trace_id = tracing.current_trace_id()
        final = result.get("final") or {"answer": "No answer was produced.", "route": "error", "passed": False}
        if final.get("route") in ("sql", "blocked"):
            metrics.RAG_QUERIES.labels(route=final["route"], passed=str(final.get("passed", False)).lower()).inc()
        return {**final, "trace_id": trace_id, "agent_steps": result.get("agent_steps", [])}
