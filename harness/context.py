"""Context management: keeps what the model sees within a budget."""
import json

DEFAULT_BUDGET_TOKENS = 1500
KEEP_RECENT_TOOL_RESULTS = 2
TRIMMED = "[Old tool result removed by the harness to save space. Call the tool again if you need it.]"


def estimate_tokens(messages: list[dict]) -> int:
    """Rough estimate: about four characters per token."""
    return sum(len(json.dumps(m)) for m in messages) // 4


def trim(messages: list[dict], budget: int = DEFAULT_BUDGET_TOKENS) -> tuple[list[dict], int]:
    """Return a copy that drops the oldest tool results until it fits, and how many were dropped.

    The newest results are always kept, so the outcome can still exceed the budget.
    """
    result = list(messages)
    tool_positions = [i for i, m in enumerate(result) if m["role"] == "tool"]
    dropped = 0
    for i in tool_positions[:-KEEP_RECENT_TOOL_RESULTS]:
        if estimate_tokens(result) <= budget:
            break
        if len(result[i]["content"]) > len(TRIMMED):
            result[i] = {**result[i], "content": TRIMMED}
            dropped += 1
    return result, dropped
