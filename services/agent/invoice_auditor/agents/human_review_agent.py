"""Human Review Gate (LangGraph human-in-the-loop) and automatic finalisation.

When the policy says "review", the run pauses with interrupt(); the checkpoint stays in
the `langgraph` schema until an auditor decides in the dashboard, which resumes the same
thread with Command(resume=...). The decision is recorded append-only in human_feedback."""

from typing import Any

from langgraph.types import interrupt

from invoice_auditor.agents.base import AgentNode
from invoice_auditor.domain.enums import ProcessingStatus


def review_gate(state: dict[str, Any]) -> str:
    return "human_review" if state.get("report", {}).get("recommendation") == "review" else "finalize"


class HumanReviewAgent(AgentNode):
    name = "human_review_agent"

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        report = state["report"]
        decision = interrupt({
            "invoice_id": state["invoice_id"],
            "invoice_number": report["invoice"].get("invoice_number"),
            "recommendation": report["recommendation"],
            "reasons": report["recommendation_reasons"],
            "question": "Approve or reject this invoice?",
        })
        # --- resumed with the auditor's decision ---
        if decision.get("decision") not in ("approve", "reject"):
            raise ValueError("review decision must be 'approve' or 'reject'")
        reviewer = decision.get("reviewer") or "auditor"
        self.c.repo.insert_feedback(
            state["invoice_id"], feedback_type="review_decision", field_name="final_decision",
            original_value=report["recommendation"], corrected_value=decision["decision"],
            comment=decision.get("comment"), corrected_by=reviewer,
        )
        self.c.repo.finalize(state["invoice_id"], decision=decision["decision"], decided_by=reviewer)
        return {"review": decision, "status": "completed",
                "_detail": f"{reviewer} decided {decision['decision']}"}


class FinalizeAgent(AgentNode):
    """Approve/reject outcomes need no human: the policy decision becomes final."""

    name = "human_review_agent"

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        recommendation = state["report"]["recommendation"]
        self.c.repo.finalize(state["invoice_id"], decision=recommendation, decided_by="policy:auto",
                             status=ProcessingStatus.COMPLETED)
        return {"status": "completed", "_detail": f"auto-{recommendation}"}


class FailureHandler(AgentNode):
    """Records why a run failed. The file and any text already extracted stay on record."""

    name = "invoice_monitor_agent"

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        message = "; ".join(f"{e['agent']}: {e['error']}" for e in state.get("errors", [])) or "unknown error"
        self.c.repo.mark_failed(state["invoice_id"], message)
        self.c.repo.record_file_event(file_name=state.get("file_name", ""), file_path=state.get("file_path", ""),
                                      checksum=state.get("checksum"), event_type="failed", detail=message[:500],
                                      invoice_id=state["invoice_id"])
        return {"status": "failed"}
