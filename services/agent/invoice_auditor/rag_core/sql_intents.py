"""Structured questions are answered straight from PostgreSQL with parameterised SQL.

Only open-ended questions go through vector retrieval and generation. The LLM never writes
SQL: each intent maps to a fixed, parameterised query (no injection surface)."""

import re
from dataclasses import dataclass, field
from typing import Any

_RECOMMENDATION_WORDS = {
    "reject": "reject", "rejected": "reject",
    "approve": "approve", "approved": "approve",
    "review": "review", "flagged": "review", "pending": "review", "held": "review",
}
_REC = re.compile(r"\b(" + "|".join(_RECOMMENDATION_WORDS) + r")\b", re.I)
_VENDOR = re.compile(r"\b(?:from|by|for vendor|of vendor)\s+(?P<vendor>[^?.,]+)", re.I)
_COUNT = re.compile(r"^\s*how many invoices\b(?P<rest>.*)$", re.I)
_LIST = re.compile(r"^\s*(?:list|show(?: me)?|which)\b.*?\binvoices\b(?P<rest>.*)$", re.I)
_STATUS = re.compile(r"\b(status|recommendation|decision|outcome)\b", re.I)
_TOTAL = re.compile(r"\b(total|amount due|how much)\b", re.I)
_OPEN_ENDED = re.compile(r"\b(why|explain|reason|describe|which line|what line|compare)\b", re.I)


@dataclass
class Intent:
    kind: str  # count | list | status | total
    recommendation: str | None = None
    vendor: str | None = None
    invoice_ids: list[str] = field(default_factory=list)


def match_intent(question: str, mentioned: list[dict[str, Any]]) -> Intent | None:
    if _OPEN_ENDED.search(question):
        return None
    rec_match = _REC.search(question)
    recommendation = _RECOMMENDATION_WORDS[rec_match.group(1).lower()] if rec_match else None
    for pattern, kind in ((_COUNT, "count"), (_LIST, "list")):
        if match := pattern.match(question):
            vendor = _VENDOR.search(match.group("rest"))
            if kind == "list" and not (recommendation or vendor):
                return Intent("list")
            return Intent(kind, recommendation, vendor.group("vendor").strip() if vendor else None)
    if mentioned and _STATUS.search(question):
        return Intent("status", invoice_ids=[m["invoice_id"] for m in mentioned])
    if mentioned and _TOTAL.search(question):
        return Intent("total", invoice_ids=[m["invoice_id"] for m in mentioned])
    return None


def answer_intent(intent: Intent, repo: Any) -> dict[str, Any]:
    if intent.kind == "count":
        n = repo.count_invoices(recommendation=intent.recommendation, vendor=intent.vendor)
        scope = " ".join(filter(None, [
            f"with outcome '{intent.recommendation}'" if intent.recommendation else "",
            f"from vendors matching '{intent.vendor}'" if intent.vendor else "",
        ]))
        return {"answer": f"{n} invoice(s) {scope}".strip() + ".", "rows": []}
    if intent.kind == "list":
        rows = repo.list_invoices(recommendation=intent.recommendation, vendor=intent.vendor)
        if not rows:
            return {"answer": "No invoices match that request.", "rows": []}
        lines = [f"{r['invoice_number'] or '(no number)'} - {r['vendor_name'] or 'unknown vendor'}, "
                 f"{r['total_amount']} {r['currency'] or ''}, {r['final_decision'] or r['recommendation'] or r['processing_status']}"
                 for r in rows]
        return {"answer": f"{len(rows)} invoice(s):\n" + "\n".join(f"- {line}" for line in lines),
                "rows": [{k: str(v) if v is not None else None for k, v in r.items()} for r in rows]}
    parts = []
    for invoice_id in intent.invoice_ids:
        s = repo.invoice_summary(invoice_id)
        if not s:
            continue
        if intent.kind == "status":
            decision = s["final_decision"] or ("awaiting human review" if s["processing_status"] == "awaiting_review"
                                               else s["processing_status"])
            parts.append(f"Invoice {s['invoice_number']} ({s['vendor_name']}): recommendation "
                         f"{(s['recommendation'] or 'none').upper()}, final decision: {decision}, "
                         f"{s['discrepancies']} discrepancy(ies) in the latest run.")
        else:
            parts.append(f"Invoice {s['invoice_number']} ({s['vendor_name']}) totals {s['total_amount']} "
                         f"{s['currency'] or ''} for PO {s['po_number'] or '(none)'}.")
    return {"answer": " ".join(parts) or "I could not find that invoice.", "rows": []}
