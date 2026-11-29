"""MCP client used by agents to discover and invoke tools.

Each agent receives a client scoped to the tools listed for it in configs/agents.yaml
(least privilege): asking for any other tool fails even though the server exposes it.
"""

import asyncio
import json
from typing import Any

from mcp.client.client import Client
from mcp.server.mcpserver import MCPServer


class ToolCallError(RuntimeError):
    """The tool reported an error or is not permitted for this agent."""


def _decode(result: Any, name: str) -> dict[str, Any]:
    text = "".join(getattr(part, "text", "") or "" for part in result.content or [])
    if result.is_error:
        raise ToolCallError(f"{name}: {text or 'tool failed'}")
    if result.structured_content:
        return dict(result.structured_content)
    return json.loads(text) if text else {}


class ToolClient:
    def __init__(self, server: MCPServer, *, agent: str = "system", allowed: set[str] | None = None) -> None:
        self._server = server
        self.agent = agent
        self.allowed = allowed

    def for_agent(self, agent: str, tools: list[str]) -> "ToolClient":
        return ToolClient(self._server, agent=agent, allowed=set(tools))

    # ---- discovery ------------------------------------------------------------
    async def adiscover(self) -> list[dict[str, Any]]:
        async with Client(self._server) as client:
            listing = await client.list_tools()
        return [
            {"name": t.name, "description": t.description, "input_schema": t.input_schema}
            for t in listing.tools
            if self.allowed is None or t.name in self.allowed
        ]

    def discover(self) -> list[dict[str, Any]]:
        return asyncio.run(self.adiscover())

    # ---- invocation -----------------------------------------------------------
    async def acall(self, name: str, **arguments: Any) -> dict[str, Any]:
        if self.allowed is not None and name not in self.allowed:
            raise ToolCallError(f"agent '{self.agent}' is not permitted to use tool '{name}'")
        payload = {k: v for k, v in arguments.items() if v is not None}
        async with Client(self._server) as client:
            result = await client.call_tool(name, payload)
        return _decode(result, name)

    def call(self, name: str, **arguments: Any) -> dict[str, Any]:
        """Synchronous call for LangGraph nodes (which run in worker threads)."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.acall(name, **arguments))
        raise RuntimeError("ToolClient.call() used inside an event loop; use 'await acall()' instead")


def validate_registry(agents: dict[str, dict[str, Any]], discovered: list[dict[str, Any]]) -> None:
    """Fail start-up if any agent references a tool the MCP server does not expose."""
    available = {t["name"] for t in discovered}
    missing = {f"{agent}:{tool}" for agent, spec in agents.items() for tool in spec.get("tools", [])
               if tool not in available}
    if missing:
        raise RuntimeError(f"agents reference tools that are not exposed over MCP: {sorted(missing)}")


# ---- process-wide registry -------------------------------------------------------------
_root: ToolClient | None = None


def set_root_client(client: ToolClient) -> None:
    global _root
    _root = client


def tools_for(agent: str) -> ToolClient:
    """Tool client scoped to the tools configs/agents.yaml grants this agent."""
    from invoice_auditor.container import get_container

    if _root is None:
        raise RuntimeError("MCP tool client not initialised")
    spec = get_container().config.agents.get(agent)
    if spec is None:
        raise ToolCallError(f"unknown agent '{agent}'")
    return _root.for_agent(agent, spec.get("tools", []))
