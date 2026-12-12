"""llama-server backend with the same interface as OllamaClient.

Talks to a server that is already running; it never starts or configures one.
Context size and tensor placement are launch flags there, so `num_ctx` in a
student's options is ignored and the launch command belongs in the run record.
"""

import os
import time

from .ollama_client import OllamaClient, OllamaError

# Ollama option name -> OpenAI-compatible request field.
_OPTIONS = {"temperature": "temperature", "top_p": "top_p", "top_k": "top_k",
            "min_p": "min_p", "seed": "seed", "num_predict": "max_tokens",
            "repeat_penalty": "repeat_penalty", "stop": "stop"}


def _ns(milliseconds):
    return None if milliseconds is None else int(milliseconds * 1_000_000)


class LlamaCppClient(OllamaClient):
    def _props(self):
        return self._request("GET", "/props", timeout=10)

    def version(self):
        return self._props().get("build_info")

    def model_digest(self, model):
        """The SHA-256 q4d_fetch verified for the file the server has loaded.

        None when the loaded file was never verified, so an unknown set of
        weights cannot be benchmarked under a known name.
        """
        path = self._props().get("model_path")
        if not path or model.lower() not in os.path.basename(path).lower():
            return None
        try:
            with open(path + ".verified", encoding="utf-8") as fh:
                return fh.read().strip() or None
        except OSError:
            return None

    def show(self, model):
        props = self._props()
        return {"parameters": props.get("default_generation_settings"),
                "details": {"model_path": props.get("model_path"),
                            "build_info": props.get("build_info"),
                            "total_slots": props.get("total_slots")}}

    def chat(self, model, messages, options=None, think=None, keep_alive="10m"):
        payload = {"model": model, "messages": messages, "stream": False}
        for name, value in (options or {}).items():
            if name in _OPTIONS:
                payload[_OPTIONS[name]] = value
        if think is not None:
            payload["chat_template_kwargs"] = {"enable_thinking": bool(think)}
        t0 = time.perf_counter()
        resp = self._request("POST", "/v1/chat/completions", payload)
        wall_s = time.perf_counter() - t0
        choices = resp.get("choices") or []
        if not choices:
            raise OllamaError(f"llama-server returned no choices: {str(resp)[:300]}")
        message = choices[0].get("message") or {}
        timings = resp.get("timings") or {}
        return {
            "content": message.get("content") or "",
            "thinking": message.get("reasoning_content"),
            "tool_calls": message.get("tool_calls"),
            "done_reason": choices[0].get("finish_reason"),
            "metrics": {
                "wall_s": round(wall_s, 3),
                "total_duration_ns": _ns(timings.get("prompt_ms", 0) + timings.get("predicted_ms", 0)),
                "load_duration_ns": None,
                "prompt_eval_count": timings.get("prompt_n"),
                "prompt_eval_duration_ns": _ns(timings.get("prompt_ms")),
                "eval_count": timings.get("predicted_n"),
                "eval_duration_ns": _ns(timings.get("predicted_ms")),
                "draft_n": timings.get("draft_n"),
                "draft_n_accepted": timings.get("draft_n_accepted"),
            },
        }

    def unload(self, model):
        """The server owns its model; whoever started it stops it."""
        return {}
