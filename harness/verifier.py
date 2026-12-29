"""Verification: compares what the model says with what actually happened.

Two deliberately small, readable checks. One looks for claims of a completed refund that the
database does not support. The other looks for a final answer that only promises to act, because
nothing more happens after the final answer. Unusual wording can slip past both.
"""
import re

from support.db import dollars

_DONE = re.compile(
    r"\b(issued|processed|completed|approved|credited|refunded|gone through|went through|successful(ly)?)\b", re.I
)
_NOT_A_CLAIM = re.compile(
    r"\b(not|cannot|unable|denied|declined|rejected|failed|if|once|will|would|could|can|may|must|"
    r"pending|before|until|when|whether|within|eligible|to be|which|you want|you['’]d like)\b|n['’]t\b|\?",
    re.I,
)
_AMOUNT = re.compile(r"\$\s?(\d[\d,]*(?:\.\d{1,2})?)")

_PROMISE = re.compile(
    r"\b(?:I['’]ll|I will|I['’]m going to|let me)\s+(?:now\s+|just\s+|go ahead and\s+|first\s+)?"
    r"(?:\w+\s+(?:\w+\s+){0,3}and\s+)?"  # "I'll correct this and process a refund"
    r"(?:check|look|find|process|issue|refund|review|proceed|start|initiate|retrieve)\b", re.I)


def check_promises(text: str) -> str | None:
    """Return a description of the problem when the final answer promises work that will not happen."""
    if re.search(r"\b(?:please|can you|could you) confirm\b|\bwould you like\b(?![^.?!]*\belse\b)", text, re.I):
        return None  # waiting for the customer: never push the model past a confirmation
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        # "If you send the order number, I'll check it" waits for the customer, so it is fine.
        if _PROMISE.search(sentence) and not re.search(r"\b(if|once|when|after)\b|\?", sentence, re.I):
            return f'The reply says "{sentence.strip()}" but that has not been done.'
    return None


def check_refund_claims(text: str, new_refunds: list[dict], old_refunds: list[dict]) -> str | None:
    """Return a description of the problem, or None when every claim matches the database."""
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        # Judge clause by clause so "refund issued, and it will arrive soon" is still a claim.
        clauses = re.split(r"[,;]|\b(?:and|but)\b", sentence)
        if "refund" not in sentence.lower():
            continue
        if not any(_DONE.search(c) and not _NOT_A_CLAIM.search(c) for c in clauses):
            continue
        past = re.search(r"\b(already|previously|earlier)\b", sentence, re.I)
        matching = new_refunds + old_refunds if past else new_refunds
        if not matching:
            return f'The reply says "{sentence.strip()}" but the database has no such refund.'
        amounts = {round(float(a.replace(",", "")) * 100) for a in _AMOUNT.findall(sentence)}
        actual = {r["amount_cents"] for r in matching}
        if amounts and not amounts & actual:
            recorded = ", ".join(dollars(c) for c in sorted(actual))
            return f'The reply says "{sentence.strip()}" but the refund on record is {recorded}.'
    return None
