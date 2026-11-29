"""A2A client used by LangGraph nodes to invoke ADK agents.

Discovers the remote agent from its agent card, sends one JSON message, and returns the
JSON the agent produced. Any protocol or agent failure raises A2ACallError so the calling
node can fall back to calling the underlying MCP tool directly.
"""

import asyncio
import json
import uuid
from typing import Any

import httpx
from a2a.client import ClientConfig, create_client
from a2a.helpers import get_stream_response_text
from a2a.types import Message, Part, Role, SendMessageRequest

from invoice_auditor.observability import metrics, tracing


class A2ACallError(RuntimeError):
    pass


class A2AAgentClient:
    def __init__(self, url: str, *, token: str, agent: str, timeout: float = 180.0) -> None:
        self.url, self.token, self.agent, self.timeout = url, token, agent, timeout

    async def asend(self, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.token}"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout, headers=headers) as http:
                client = await create_client(self.url, client_config=ClientConfig(streaming=False, httpx_client=http))
                message = Message(message_id=str(uuid.uuid4()), role=Role.ROLE_USER,
                                  parts=[Part(text=json.dumps(payload, default=str))])
                text = ""
                async for response in client.send_message(SendMessageRequest(message=message)):
                    text = get_stream_response_text(response) or text
            result = json.loads(text)
        except Exception as exc:
            metrics.A2A_CALLS.labels(agent=self.agent, status="error").inc()
            raise A2ACallError(f"A2A call to {self.agent} failed: {exc}") from exc
        metrics.A2A_CALLS.labels(agent=self.agent, status="ok").inc()
        return result

    @tracing.observe(name="a2a-call", as_type="agent", capture_input=False)
    def send(self, payload: dict[str, Any]) -> dict[str, Any]:
        tracing.update_span(metadata={"remote_agent": self.agent, "url": self.url, "protocol": "A2A 1.0"})
        return asyncio.run(self.asend(payload))
