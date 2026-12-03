"""Capture the Ollama side of the stage 3 round-trip.

Runs against the Windows Ollama service, on the experimental tag only. The
deployed tags are never addressed here.

Two things are collected, and they answer different questions:

- **prompt token counts**, from `prompt_eval_count` in raw mode. The GGUF side
  cannot hand back token ids, so counts are the comparable quantity; a
  tokenizer that split text differently would show up here.
- **greedy generations**, from the same rendered prompts the HF side used, sent
  with `raw=true` so Ollama's renderer is bypassed. That is deliberate: the
  renderer is a separate variable, and this comparison is about whether the
  converted *weights and tokenizer* behave the same. Whether the renderer
  reproduces the HF template is checked separately, by rendering through the
  normal path.

Standard library only, per CLAUDE.md.
"""
import json
import os
import sys
import urllib.request
import functools
from pathlib import Path

print = functools.partial(print, flush=True)

HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
# Ollama auto-selected a 125000-token context for this model, which pushed 27%
# of a 17.9 GB F16 model onto CPU and made the first probe time out after 900s.
# Every prompt here is a few hundred tokens at most, so a small explicit context
# measures exactly the same behaviour while keeping the weights on the GPU.
NUM_CTX = int(os.environ.get("EXP_NUM_CTX", "4096"))
MODEL = os.environ.get("EXP_MODEL", "mimo-untrained-f16:exp-roundtrip")
HF_SIDE = Path(os.environ.get("HF_SIDE", r"D:\LLM-Models\roundtrip\hf-side.json"))
OUT = Path(os.environ.get("OLLAMA_SIDE_OUT", r"D:\LLM-Models\roundtrip\ollama-side.json"))

PROBES = {
    "ascii_short": "Compute the SHA-256 of a file and report it.",
    "cjk": "\u8acb\u8b80\u53d6\u6a94\u6848\u4e26\u56de\u5831\u96dc\u6e4a\u503c\u3002",
    "code": "def f(x):\n    return x * 2\n",
    "special": "<|im_start|>user\nhi<|im_end|>",
}


def post(path, payload, timeout=600):
    # Apply the context size to every request, so none of them triggers a
    # reload with different settings.
    payload.setdefault("options", {}).setdefault("num_ctx", NUM_CTX)
    req = urllib.request.Request(
        HOST + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    hf = json.loads(HF_SIDE.read_text(encoding="utf-8"))
    info = {"model": MODEL, "host": HOST, "mode": "raw", "num_ctx": NUM_CTX}
    failures = []

    # Does it load at all? block_count in the metadata says 33 while the file
    # carries 32 blocks, so this is a real question, not a formality.
    try:
        r = post("/api/generate", {"model": MODEL, "prompt": "hi", "raw": True,
                                   "stream": False,
                                   "options": {"num_predict": 1, "num_ctx": NUM_CTX}})
        info["loads"] = True
        info["load_probe_response"] = r.get("response")
    except Exception as e:
        info["loads"] = False
        info["load_error"] = f"{type(e).__name__}: {e}"
        failures.append("the model did not load: " + info["load_error"])
        info["failures"] = failures
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        print("LOADS=False")
        print(info["load_error"])
        return 1
    print("LOADS=True")

    counts = {}
    for name, text in PROBES.items():
        r = post("/api/generate", {"model": MODEL, "prompt": text, "raw": True,
                                   "stream": False,
                                   "options": {"num_predict": 1, "num_ctx": NUM_CTX}})
        counts[name] = r.get("prompt_eval_count")
        print(f"  prompt_eval_count[{name}] = {counts[name]}")
    info["tokenizer"] = {"probe_counts": counts}

    gens = {}
    raw_gens = {}
    for key, rendered in (hf.get("rendered") or {}).items():
        r = post("/api/generate", {
            "model": MODEL, "prompt": rendered, "raw": True, "stream": False,
            "options": {"temperature": 0, "top_k": 1, "top_p": 1, "seed": 20261203,
                        "num_predict": 96},
        })
        raw_gens[key] = r.get("response")
        gens[key] = r.get("response")
        info.setdefault("stop_reason", {})[key] = r.get("done_reason")
        info.setdefault("eval_count", {})[key] = r.get("eval_count")
        print(f"--- generation[{key}] ({r.get('eval_count')} tokens, "
              f"done_reason={r.get('done_reason')}) ---")
        print((r.get("response") or "")[:600])
    info["generations_raw"] = raw_gens

    # The HF side decoded with special tokens kept, so its text carries the
    # trailing <|im_end|>. Ollama stops at it and does not echo it. Appending it
    # back where the stop reason says that is why generation ended is a
    # normalisation, not a concession: it is recorded here, and it is applied
    # only on that condition.
    norm = {}
    for key, text in gens.items():
        t = text or ""
        if info["stop_reason"].get(key) == "stop" and not t.endswith("<|im_end|>"):
            t = t + "<|im_end|>"
        norm[key] = t
    info["generations"] = norm
    info["normalisations"] = [
        "appended <|im_end|> where done_reason == 'stop', because Ollama "
        "consumes the stop token and the HF side decoded it"
    ]

    sys.path.insert(0, r"D:\Local-LLM-Lab")
    from lab.roundtrip import tool_call_shape, tool_call_detail
    info["tool_call_shape"] = tool_call_shape(norm.get("with_tools", ""))
    info["tool_call_detail"] = tool_call_detail(norm.get("with_tools", ""))
    print("tool_call_shape=" + str(info["tool_call_shape"]))

    # Separately: does Ollama's named renderer reproduce the HF chat template?
    # Non-raw, so the renderer runs. A difference here is a deployment finding
    # even when the weights round-trip perfectly.
    try:
        r = post("/api/chat", {
            "model": MODEL, "stream": False,
            "messages": [{"role": "user", "content": "Reply with exactly: READY"}],
            "options": {"temperature": 0, "top_k": 1, "seed": 20261203,
                        "num_predict": 32},
        })
        info["renderer_path"] = {
            "ok": True,
            "message_content": (r.get("message") or {}).get("content"),
            "thinking": (r.get("message") or {}).get("thinking"),
            "tool_calls": (r.get("message") or {}).get("tool_calls"),
        }
        print("renderer_path content=" + repr(info["renderer_path"]["message_content"])[:200])
    except Exception as e:
        info["renderer_path"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        print("renderer_path FAILED: " + info["renderer_path"]["error"])

    info["failures"] = failures
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote=" + str(OUT))
    return 0


sys.exit(main())
