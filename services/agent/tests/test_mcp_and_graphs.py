from invoice_auditor.agents.human_review_agent import review_gate
from invoice_auditor.agents.rag.reflection_agent import route_after_reflection
from invoice_auditor.mcp_tools.client import ToolCallError, ToolClient, validate_registry
from invoice_auditor.mcp_tools.server import build_mcp_server

REQUIRED_TOOLS = {"invoice_watcher", "data_harvester", "lang_bridge", "data_completeness_checker",
                  "business_validation", "insight_reporter", "vector_indexer", "semantic_retriever",
                  "chunk_ranker", "response_synthesizer", "rag_evaluator"}


def test_all_tools_discoverable_over_mcp_and_registry_valid(config):
    discovered = ToolClient(build_mcp_server()).discover()
    assert {t["name"] for t in discovered} == REQUIRED_TOOLS
    validate_registry(config.agents, discovered)


def test_tool_access_is_scoped_per_agent():
    scoped = ToolClient(build_mcp_server()).for_agent("extractor_agent", ["data_harvester"])
    assert [t["name"] for t in scoped.discover()] == ["data_harvester"]
    try:
        scoped.call("lang_bridge", text="hola")
        raise AssertionError("expected ToolCallError")
    except ToolCallError as exc:
        assert "not permitted" in str(exc)


def test_pure_tool_runs_over_mcp():
    result = ToolClient(build_mcp_server()).call(
        "chunk_ranker", query="unit price", chunks=[{"chunk_text": "unit price 93,50", "score": 0.5}], top_n=1)
    assert result["ranked"][0]["rerank_score"] > 0


def test_graphs_compile_with_expected_nodes(fake_container):
    from invoice_auditor.graph.invoice_workflow import build_processing_graph, build_revalidation_graph
    from invoice_auditor.graph.rag_workflow import build_rag_graph

    processing = set(build_processing_graph(None).get_graph().nodes)
    assert {"extract", "translate", "validate_data", "validate_business", "report", "index", "human_review",
            "finalize", "fail"} <= processing
    revalidation = set(build_revalidation_graph(None).get_graph().nodes)
    assert "apply_corrections" in revalidation and "extract" not in revalidation
    assert {"route_query", "retrieve", "augment", "generate", "reflect", "finalize"} <= set(
        build_rag_graph().get_graph().nodes)


def test_review_gate():
    assert review_gate({"report": {"recommendation": "review"}}) == "human_review"
    assert review_gate({"report": {"recommendation": "reject"}}) == "finalize"


def test_reflection_loop_retries_until_threshold_or_limit(fake_container):
    assert route_after_reflection({"scores": {"overall": 0.71}, "attempt": 1}) == "finalize"
    assert route_after_reflection({"scores": {"overall": 0.70}, "attempt": 1}) == "retrieve"  # must be > 0.7
    assert route_after_reflection({"scores": {"overall": 0.2}, "attempt": 3}) == "retrieve"
    assert route_after_reflection({"scores": {"overall": 0.2}, "attempt": 4}) == "finalize"  # 1 try + 3 retries
