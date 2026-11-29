"""Builds the A2A applications for the ADK agents and protects them with bearer auth.

The A2A apps are mounted inside the agent service at /a2a/<agent>/ so the deployment keeps
its six containers. Because they are reached over HTTP through their agent cards, moving an
ADK agent into its own container later only means changing PUBLIC_BASE_URL for it.
"""

import hmac
import json
from dataclasses import dataclass

from google.adk.a2a.utils.agent_to_a2a import to_a2a
from starlette.applications import Starlette
from starlette.types import ASGIApp, Receive, Scope, Send

from invoice_auditor.a2a_protocol.agent_cards import build_agent_card
from invoice_auditor.adk_agents.reporting_agent import build_reporting_agent
from invoice_auditor.adk_agents.translation_agent import build_translation_agent
from invoice_auditor.observability import metrics


class BearerAuthMiddleware:
    """Agent cards stay public (discovery); every JSON-RPC call needs the shared token."""

    def __init__(self, app: ASGIApp, token: str, agent: str) -> None:
        self.app, self.token, self.agent = app, token.encode(), agent

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or (scope["method"] == "GET" and scope["path"].endswith("agent-card.json")):
            await self.app(scope, receive, send)
            return
        header = dict(scope.get("headers") or []).get(b"authorization", b"")
        if not hmac.compare_digest(header, b"Bearer " + self.token):
            metrics.A2A_CALLS.labels(agent=self.agent, status="unauthorized").inc()
            body = json.dumps({"error": "missing or invalid bearer token"}).encode()
            await send({"type": "http.response.start", "status": 401,
                        "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")]})
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)


@dataclass
class A2AApp:
    key: str
    starlette: Starlette  # needed to run its lifespan (route registration)
    asgi: ASGIApp         # what gets mounted (with auth)


def build_a2a_apps(*, base_url: str, token: str) -> list[A2AApp]:
    apps = []
    for key, agent in (("translation", build_translation_agent()), ("reporting", build_reporting_agent())):
        card = build_agent_card(key, name=agent.name, description=agent.description, base_url=base_url)
        app = to_a2a(agent, agent_card=card)
        apps.append(A2AApp(key=key, starlette=app, asgi=BearerAuthMiddleware(app, token, agent.name)))
    return apps
