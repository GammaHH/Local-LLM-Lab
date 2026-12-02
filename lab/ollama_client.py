"""Minimal Ollama HTTP client. Uses only per-request options; never changes
server-wide settings. Every response's timing and token counts are kept as
reported by Ollama (durations are nanoseconds)."""

import json
import time
import urllib.error
import urllib.request


class OllamaError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, base_url, timeout_s=1800):
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s

    def _request(self, method, path, payload=None, timeout=None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout_s) as resp:
                body = resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:500]
            raise OllamaError(f"HTTP {e.code} on {path}: {detail}") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise OllamaError(f"cannot reach Ollama at {self.base_url}{path}: {e}") from e
        return json.loads(body) if body else {}

    def version(self):
        return self._request("GET", "/api/version", timeout=10).get("version")

    def list_models(self):
        return self._request("GET", "/api/tags", timeout=10).get("models", [])

    def model_digest(self, model):
        for m in self.list_models():
            if m.get("name") == model or m.get("model") == model:
                return m.get("digest")
        return None

    def show(self, model):
        return self._request("POST", "/api/show", {"model": model}, timeout=30)

    def chat(self, model, messages, options=None, think=None, keep_alive="10m"):
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "keep_alive": keep_alive,
        }
        if options:
            payload["options"] = options
        if think is not None:
            payload["think"] = think
        t0 = time.perf_counter()
        resp = self._request("POST", "/api/chat", payload)
        wall_s = time.perf_counter() - t0
        msg = resp.get("message", {}) or {}
        return {
            "content": msg.get("content", ""),
            "thinking": msg.get("thinking"),
            "done_reason": resp.get("done_reason"),
            "metrics": {
                "wall_s": round(wall_s, 3),
                "total_duration_ns": resp.get("total_duration"),
                "load_duration_ns": resp.get("load_duration"),
                "prompt_eval_count": resp.get("prompt_eval_count"),
                "prompt_eval_duration_ns": resp.get("prompt_eval_duration"),
                "eval_count": resp.get("eval_count"),
                "eval_duration_ns": resp.get("eval_duration"),
            },
        }

    def unload(self, model):
        """Ask Ollama to unload this model now (keep_alive=0). Per-request only."""
        return self._request("POST", "/api/generate", {"model": model, "keep_alive": 0}, timeout=120)
