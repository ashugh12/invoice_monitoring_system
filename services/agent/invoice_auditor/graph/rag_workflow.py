"""Agentic RAG workflow.

    START -> route_query --sql/blocked--> END
                 | rag
                 v
             retrieve -> augment -> generate -> reflect --overall > 0.7--> finalize -> END
                ^                                  |
                +------- retry (max RAG_MAX_RETRIES) +
"""

from typing import Any

from langgraph.graph import END, START, StateGraph

from invoice_auditor.agents.rag.augmentation_agent import AugmentationAgent
from invoice_auditor.agents.rag.generation_agent import GenerationAgent
from invoice_auditor.agents.rag.query_router import QueryRouter
from invoice_auditor.agents.rag.reflection_agent import RagFinalizer, ReflectionAgent, route_after_reflection
from invoice_auditor.agents.rag.retrieval_agent import RetrievalAgent
from invoice_auditor.graph.state import RAGState


def _after_route(state: dict[str, Any]) -> str:
    return "retrieve" if state.get("route") == "rag" else END


def _continue_or_finalize(next_node: str):
    def route(state: dict[str, Any]) -> str:
        return "finalize" if state.get("status") == "failed" else next_node

    return route


def build_rag_graph():
    graph = StateGraph(RAGState)
    graph.add_node("route_query", QueryRouter())
    graph.add_node("retrieve", RetrievalAgent())
    graph.add_node("augment", AugmentationAgent())
    graph.add_node("generate", GenerationAgent())
    graph.add_node("reflect", ReflectionAgent())
    graph.add_node("finalize", RagFinalizer())

    graph.add_edge(START, "route_query")
    graph.add_conditional_edges("route_query", _after_route, {"retrieve": "retrieve", END: END})
    graph.add_conditional_edges("retrieve", _continue_or_finalize("augment"), ["augment", "finalize"])
    graph.add_conditional_edges("augment", _continue_or_finalize("generate"), ["generate", "finalize"])
    graph.add_conditional_edges("generate", _continue_or_finalize("reflect"), ["reflect", "finalize"])
    graph.add_conditional_edges("reflect", route_after_reflection, {"retrieve": "retrieve", "finalize": "finalize"})
    graph.add_edge("finalize", END)
    return graph.compile(name="agentic-rag")
