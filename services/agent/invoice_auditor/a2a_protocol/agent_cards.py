"""Agent cards advertise each ADK agent's skills, endpoint and auth scheme (A2A 1.0)."""

from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentProvider,
    AgentSkill,
    HTTPAuthSecurityScheme,
    SecurityScheme,
)

from invoice_auditor import __version__

SKILLS = {
    "translation": AgentSkill(
        id="translate_invoice",
        name="Translate invoice to English",
        description="Detects the source language, translates invoice text and line-item descriptions into "
                    "English, returns a confidence score and flags embedded model instructions.",
        tags=["translation", "multilingual", "invoice"],
        examples=['{"text": "FACTURA ...", "segments": ["Transporte por carretera"]}'],
        input_modes=["application/json"],
        output_modes=["application/json"],
    ),
    "reporting": AgentSkill(
        id="audit_report",
        name="Write invoice audit report",
        description="Builds the audit report with discrepancy summary, missing fields, translation confidence and a "
                    "rule-based recommendation (approve, review or reject), plus an executive summary.",
        tags=["reporting", "audit", "recommendation"],
        input_modes=["application/json"],
        output_modes=["application/json"],
    ),
}


def build_agent_card(key: str, *, name: str, description: str, base_url: str) -> AgentCard:
    return AgentCard(
        name=name,
        description=description,
        version=__version__,
        provider=AgentProvider(organization="AI Invoice Auditor", url=base_url),
        supported_interfaces=[AgentInterface(url=f"{base_url.rstrip('/')}/a2a/{key}/", protocol_binding="JSONRPC",
                                             protocol_version="1.0")],
        capabilities=AgentCapabilities(streaming=False),
        default_input_modes=["application/json"],
        default_output_modes=["application/json"],
        skills=[SKILLS[key]],
        security_schemes={
            "bearer": SecurityScheme(http_auth_security_scheme=HTTPAuthSecurityScheme(
                scheme="bearer", description="Shared service token (A2A_SHARED_TOKEN)")),
        },
    )
