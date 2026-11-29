"""Invoice audit workflow.

Processing graph (new invoice):

    START -> extract -> translate -> validate_data -> validate_business -> report -> index
                                                                                     |
                                                       review_gate: recommendation == review?
                                                          yes -> human_review (interrupt) -> END
                                                          no  -> finalize -> END
    any agent failure -> fail -> END

Revalidation graph (after a human correction) is the same graph entered at
`apply_corrections` instead of extract/translate: OCR and translation are never repeated.
"""

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from invoice_auditor.agents.business_validation_agent import BusinessValidationAgent
from invoice_auditor.agents.correction_loader import CorrectionLoader
from invoice_auditor.agents.data_validation_agent import DataValidationAgent
from invoice_auditor.agents.extractor_agent import ExtractorAgent
from invoice_auditor.agents.human_review_agent import FailureHandler, FinalizeAgent, HumanReviewAgent, review_gate
from invoice_auditor.agents.indexing_agent import IndexingAgent
from invoice_auditor.agents.reporting_agent import ReportingAgentProxy
from invoice_auditor.agents.translation_agent import TranslationAgentProxy
from invoice_auditor.graph.state import InvoiceState


def _next_or_fail(next_node: str):
    def route(state: dict[str, Any]) -> str:
        return "fail" if state.get("status") == "failed" else next_node

    route.__name__ = f"to_{next_node}_or_fail"
    return route


def _build(entry: str, checkpointer: BaseCheckpointSaver | None):
    graph = StateGraph(InvoiceState)
    if entry == "extract":
        graph.add_node("extract", ExtractorAgent())
        graph.add_node("translate", TranslationAgentProxy())
        chain = ["extract", "translate", "validate_data"]
    else:
        graph.add_node("apply_corrections", CorrectionLoader())
        chain = ["apply_corrections", "validate_data"]
    graph.add_node("validate_data", DataValidationAgent())
    graph.add_node("validate_business", BusinessValidationAgent())
    graph.add_node("report", ReportingAgentProxy())
    graph.add_node("index", IndexingAgent())
    graph.add_node("human_review", HumanReviewAgent())
    graph.add_node("finalize", FinalizeAgent())
    graph.add_node("fail", FailureHandler())

    chain += ["validate_business", "report", "index"]
    graph.add_edge(START, chain[0])
    for current, nxt in zip(chain, chain[1:], strict=False):
        graph.add_conditional_edges(current, _next_or_fail(nxt), {nxt: nxt, "fail": "fail"})
    graph.add_conditional_edges("index", review_gate, {"human_review": "human_review", "finalize": "finalize"})
    for terminal in ("human_review", "finalize", "fail"):
        graph.add_edge(terminal, END)
    return graph.compile(checkpointer=checkpointer, name=f"invoice-audit-{entry}")


def build_processing_graph(checkpointer: BaseCheckpointSaver | None):
    return _build("extract", checkpointer)


def build_revalidation_graph(checkpointer: BaseCheckpointSaver | None):
    return _build("apply_corrections", checkpointer)
