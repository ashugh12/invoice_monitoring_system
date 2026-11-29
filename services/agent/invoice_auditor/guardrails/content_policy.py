"""Input and output policy for the question-answering assistant."""

import re
from dataclasses import dataclass

from invoice_auditor.guardrails.pii import PiiMasker
from invoice_auditor.guardrails.prompt_injection import PromptInjectionDetector
from invoice_auditor.observability import metrics


@dataclass
class PolicyDecision:
    allowed: bool
    reason: str | None = None
    message: str | None = None


class QuestionPolicy:
    def __init__(self, cfg: dict, detector: PromptInjectionDetector) -> None:
        rag = cfg.get("rag", {})
        self.max_chars = int(rag.get("max_question_chars", 1000))
        self.blocked = [re.compile(p, re.IGNORECASE) for p in rag.get("blocked_topics", [])]
        self.refusal = rag.get("refusal_message", "I can only answer questions about invoices.")
        self.detector = detector

    def check(self, question: str) -> PolicyDecision:
        if not question or not question.strip():
            return PolicyDecision(False, "empty", "Please type a question about an invoice.")
        if len(question) > self.max_chars:
            return PolicyDecision(False, "too_long", f"Questions are limited to {self.max_chars} characters.")
        if self.detector.scan(question, source="question"):
            metrics.GUARDRAIL_EVENTS.labels(guardrail="question_injection", action="blocked").inc()
            return PolicyDecision(False, "prompt_injection",
                                  "That question contains instructions for the assistant, so it was not run. "
                                  "Ask about invoice content, vendors, amounts or audit findings.")
        if any(p.search(question) for p in self.blocked):
            metrics.GUARDRAIL_EVENTS.labels(guardrail="blocked_topic", action="blocked").inc()
            return PolicyDecision(False, "blocked_topic", self.refusal)
        return PolicyDecision(True)


class AnswerPolicy:
    def __init__(self, masker: PiiMasker) -> None:
        self.masker = masker

    def apply(self, answer: str) -> tuple[str, bool]:
        masked = self.masker.mask(answer)
        changed = masked != answer
        if changed:
            metrics.GUARDRAIL_EVENTS.labels(guardrail="answer_pii", action="masked").inc()
        return masked, changed
