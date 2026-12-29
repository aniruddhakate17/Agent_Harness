"""The model side of "agent = model + harness": messages in, one message out."""
import os
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

DEFAULT_MODEL = os.environ.get("HARNESS_MODEL", "qwen3:4b-instruct")
# Leave one core free: using every core made generation several times slower in testing.
THREADS = int(os.environ.get("HARNESS_THREADS", max(1, (os.cpu_count() or 2) - 1)))
OLLAMA_URL = os.environ.get("HARNESS_OLLAMA_URL", "http://127.0.0.1:11434")


class ModelError(Exception):
    """The model could not be reached or did not answer usefully."""


@dataclass
class ModelReply:
    text: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)  # [{"name", "arguments"}]
    stats: dict[str, Any] = field(default_factory=dict)


class ModelClient(Protocol):
    name: str

    def chat(self, messages: list[dict], tools: list[dict]) -> ModelReply: ...

    def status(self) -> dict[str, Any]: ...


class OllamaClient:
    def __init__(self, name: str = DEFAULT_MODEL, url: str = OLLAMA_URL, timeout: float = 240):
        self.name, self.url, self.timeout = name, url, timeout

    def chat(self, messages: list[dict], tools: list[dict]) -> ModelReply:
        body = {
            "model": self.name,
            "messages": messages,
            "stream": False,
            "think": False,
            "keep_alive": "30m",
            "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 600, "num_thread": THREADS},
        }
        if tools:
            body["tools"] = tools
        try:
            response = httpx.post(f"{self.url}/api/chat", json=body, timeout=self.timeout)
            response.raise_for_status()
            data = response.json()
        except httpx.TimeoutException as exc:
            raise ModelError(f"The model did not answer within {self.timeout:.0f} seconds.") from exc
        except httpx.HTTPStatusError as exc:
            raise ModelError(f"Ollama returned an error: {exc.response.text[:300]}") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise ModelError(f"Could not reach Ollama at {self.url}. Is it running?") from exc

        message = data.get("message", {})
        calls = [
            {"name": c["function"]["name"], "arguments": c["function"].get("arguments") or {}}
            for c in message.get("tool_calls") or []
        ]
        return ModelReply(
            text=(message.get("content") or "").strip(),
            tool_calls=calls,
            stats={
                "seconds": round(data.get("total_duration", 0) / 1e9, 1),
                "load_seconds": round(data.get("load_duration", 0) / 1e9, 2),
                "prompt_seconds": round(data.get("prompt_eval_duration", 0) / 1e9, 2),
                "output_seconds": round(data.get("eval_duration", 0) / 1e9, 2),
                "prompt_tokens": data.get("prompt_eval_count"),
                "output_tokens": data.get("eval_count"),
            },
        )

    def status(self) -> dict[str, Any]:
        """Is Ollama up, and which models are in memory right now?"""
        try:
            version = httpx.get(f"{self.url}/api/version", timeout=3).raise_for_status().json()["version"]
            models = httpx.get(f"{self.url}/api/ps", timeout=3).raise_for_status().json().get("models") or []
        except (httpx.HTTPError, ValueError, KeyError):
            return {"reachable": False, "threads": THREADS, "loaded": []}
        return {
            "reachable": True,
            "version": version,
            "threads": THREADS,
            "loaded": [{"name": m["name"], "bytes": m.get("size", 0), "gpu_bytes": m.get("size_vram", 0)} for m in models],
        }
