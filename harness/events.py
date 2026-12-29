"""Trace events. Every step of a run is recorded as one of these."""
import time
from collections.abc import Callable
from typing import Any

MODEL = "MODEL"      # the language model produced this
HARNESS = "HARNESS"  # ordinary code did this

Emit = Callable[[dict[str, Any]], None]


def event(source: str, type_: str, title: str, **data: Any) -> dict[str, Any]:
    return {"source": source, "type": type_, "title": title, "data": data, "time": time.time()}
