"""Health of the stack, the agent registry and the search index."""

import pandas as pd
import streamlit as st

from dashboard import agent_client


def render() -> None:
    st.title("System status")
    health = agent_client.health()
    if health.get("status") == "ok":
        st.success("All services are working.")
    elif health.get("status") == "unreachable":
        st.error("The audit service cannot be reached. Check the agent container with `docker compose logs agent`.")
        return
    else:
        st.warning("Some services are not working; invoices may wait until they recover.")

    deps = health.get("dependencies", {})
    columns = st.columns(len(deps) or 1)
    for column, (name, state) in zip(columns, deps.items(), strict=False):
        column.metric(name.replace("_", " ").title(), state)
    llm = health.get("llm", {})
    st.caption(f"Language models: {health.get('llm_mode')} ({llm.get('status', '-')}), generation "
               f"{llm.get('generation_model', '-')}, embeddings {llm.get('embedding_model', '-')}. "
               f"Tracing: {health.get('tracing')}. "
               f"Tools available over MCP: {health.get('mcp_tools')}. Agents reachable over A2A: "
               f"{', '.join(health.get('a2a_agents', [])) or 'none'}.")

    try:
        registry = agent_client.agents()["agents"]
        index = agent_client.index_status()
    except agent_client.AgentError as exc:
        st.error(str(exc))
        return
    st.subheader("Agents")
    st.dataframe(pd.DataFrame([{
        "Agent": a.get("title", a["name"]), "Framework": a.get("framework"), "Reached via": a.get("transport", "in process"),
        "Tools": ", ".join(a.get("tools", [])), "Uses a language model": "yes" if a.get("uses_llm") else "no",
    } for a in registry]), hide_index=True, width="stretch")

    st.subheader("Search index")
    st.write(f"{index['points']} passages indexed from {index['indexable_invoices']} invoices "
             f"(embedding model {index['embedding_model']}).")
    if st.button("Rebuild search index"):
        try:
            result = agent_client.reindex()
            st.success(f"Rebuilt from the database: {result['chunks']} passages from {result['invoices']} invoices.")
        except agent_client.AgentError as exc:
            st.error(str(exc))
