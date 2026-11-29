"""Question answering over processed invoices (agentic RAG in the agent service)."""

import uuid

import streamlit as st

from dashboard import agent_client, db
from dashboard.views.common import database_error

EXAMPLES = ["Which invoices were rejected?", "Why was the German invoice rejected?",
            "What unit price was charged for road haulage?", "How many invoices need review?"]


def _scope() -> list[str] | None:
    try:
        frame = db.invoices()
    except Exception as exc:
        database_error(exc)
        return None
    labels = {"": "All invoices"}
    for r in frame.to_dict("records") if not frame.empty else []:
        if r["invoice_number"]:
            labels[r["invoice_id"]] = f"{r['invoice_number']} ({r['vendor_name']})"
    choice = st.selectbox("Search in", list(labels), format_func=labels.get)
    return [choice] if choice else None


def _show_answer(result: dict) -> None:
    st.markdown(result.get("answer", ""))
    route = result.get("route")
    if route == "sql":
        st.caption("Answered directly from the audit database.")
    elif route == "blocked":
        st.caption("Not run: the question did not pass the assistant's safety checks.")
    elif route == "rag":
        scores = result.get("scores") or {}
        overall = scores.get("overall", 0)
        if result.get("passed"):
            st.caption(f"Quality score {overall:.2f} (relevance {scores.get('answer_relevance', 0):.2f}, "
                       f"grounding {scores.get('groundedness', 0):.2f}); answered on attempt "
                       f"{result.get('best_attempt')} of {result.get('attempts')}.")
        else:
            st.warning(f"This answer scored {overall:.2f}, below the {result.get('threshold', 0.7):.2f} bar after "
                       f"{result.get('attempts')} attempts. Check the sources before relying on it.")
        sources = result.get("sources") or []
        if sources:
            with st.expander(f"Sources ({len(sources)})"):
                for i, source in enumerate(sources, start=1):
                    st.markdown(f"**S{i}** {source.get('source_type', '').replace('_', ' ')} of invoice "
                                f"{source.get('invoice_number')}")
                    st.caption(source.get("preview", ""))


def render() -> None:
    st.title("Ask about invoices")
    st.caption("Answers come only from processed invoices and their audit reports, with sources.")
    scope = _scope()
    st.session_state.setdefault("chat", [])
    st.session_state.setdefault("chat_session", str(uuid.uuid4()))

    for message in st.session_state["chat"]:
        with st.chat_message(message["role"]):
            if message["role"] == "user":
                st.markdown(message["content"])
            else:
                _show_answer(message["content"])

    question = st.chat_input("Ask about an invoice, a vendor or an audit finding")
    if not st.session_state["chat"] and not question:
        columns = st.columns(len(EXAMPLES))
        for column, example in zip(columns, EXAMPLES, strict=True):
            if column.button(example, width="stretch"):
                question = example
    if not question:
        return
    st.session_state["chat"].append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"), st.spinner("Searching the audit records..."):
        try:
            result = agent_client.ask(question, scope, st.session_state["chat_session"])
        except agent_client.AgentError as exc:
            result = {"answer": f"The question could not be answered: {exc}", "route": "error"}
        _show_answer(result)
    st.session_state["chat"].append({"role": "assistant", "content": result})
