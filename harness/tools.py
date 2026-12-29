"""Tool registry: describes tools to the model, checks its arguments, runs the code."""
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


class ToolError(Exception):
    """An expected failure. Its message goes back to the model so it can recover."""


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, dict[str, str]]  # name -> {"type", "description"}; all are required
    run: Callable[..., Any]


def _type_ok(value: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    raise ValueError(f"unsupported parameter type: {expected}")


class ToolRegistry:
    def __init__(self, tools: list[Tool], fail_once: str | None = None):
        self._tools = {t.name: t for t in tools}
        self._fail_once = fail_once  # fault injection, for the error recovery demo

    def schemas(self) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": {
                        "type": "object",
                        "properties": t.parameters,
                        "required": list(t.parameters),
                    },
                },
            }
            for t in self._tools.values()
        ]

    def validate(self, name: str, arguments: Any) -> None:
        tool = self._tools.get(name)
        if tool is None:
            raise ToolError(f"Unknown tool '{name}'. Available tools: {', '.join(self._tools)}.")
        if not isinstance(arguments, dict):
            raise ToolError("Arguments must be an object.")
        missing = [p for p in tool.parameters if p not in arguments]
        unknown = [p for p in arguments if p not in tool.parameters]
        if missing:
            raise ToolError(f"Missing argument(s): {', '.join(missing)}.")
        if unknown:
            raise ToolError(f"Unknown argument(s): {', '.join(unknown)}.")
        for param, spec in tool.parameters.items():
            if not _type_ok(arguments[param], spec["type"]):
                raise ToolError(f"Argument '{param}' must be a {spec['type']}.")

    def execute(self, name: str, arguments: dict) -> Any:
        if name == self._fail_once:
            self._fail_once = None
            raise ToolError("Payment service timed out. Nothing was changed. It is safe to try again.")
        return self._tools[name].run(**arguments)
