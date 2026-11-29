"""Masks sensitive financial identifiers before text leaves the system boundary
(RAG answers, prompts for question answering, observability traces)."""

import re

_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,4})?\b")
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
_PHONE = re.compile(r"(?<!\w)\+?\d[\d ()/-]{8,}\d\b")


def _luhn_ok(digits: str) -> bool:
    total, parity = 0, len(digits) % 2
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == parity:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
    return total % 10 == 0


class PiiMasker:
    def __init__(self, *, iban: bool = True, cards: bool = True, emails: bool = False, phones: bool = False) -> None:
        self.iban, self.cards, self.emails, self.phones = iban, cards, emails, phones

    @classmethod
    def from_config(cls, cfg: dict) -> "PiiMasker":
        return cls(
            iban=cfg.get("mask_iban", True),
            cards=cfg.get("mask_card_numbers", True),
            emails=cfg.get("mask_emails", False),
            phones=cfg.get("mask_phone_numbers", False),
        )

    def mask(self, text: str) -> str:
        if not text:
            return text
        if self.iban:
            text = _IBAN.sub(lambda m: m.group(0)[:4] + " **** **** " + m.group(0).replace(" ", "")[-4:], text)
        if self.cards:
            def _card(m: re.Match) -> str:
                digits = re.sub(r"\D", "", m.group(0))
                return "**** **** **** " + digits[-4:] if 13 <= len(digits) <= 19 and _luhn_ok(digits) else m.group(0)
            text = _CARD.sub(_card, text)
        if self.emails:
            text = _EMAIL.sub("[email]", text)
        if self.phones:
            text = _PHONE.sub("[phone]", text)
        return text

    def contains_pii(self, text: str) -> bool:
        return self.mask(text) != text
