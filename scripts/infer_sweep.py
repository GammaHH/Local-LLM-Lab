"""Find the highest-precision configuration that runs entirely on the GPU.

Inference feasibility, which is a different question from QLoRA training
feasibility and must not be confused with it: inference holds weights plus a KV
cache, while training additionally holds activations, gradients and optimizer
state. A context length that serves beautifully here can still be impossible to
train at. The two budgets are reported separately and never combined.

Method, and why it is cheap. Ollama allocates the whole KV cache when the model
loads, so whether a given context fits on the GPU is settled by *loading* at
that context and reading the CPU/GPU split -- there is no need to fill the
context to find out. One short request forces the load; one longer request
measures throughput. Escalation stops at the first context that spills, because
every larger one spills further.

Throughput comes from Ollama's own counters rather than wall clock:
prompt_eval_count/prompt_eval_duration for prefill and
eval_count/eval_duration for generation, which excludes load and queue time.

Tool-call behaviour is re-verified at every quantisation level against the F16
reference, because a quantisation that still speaks fluently can lose a
structured output format, and that loss is silent in a perplexity number.

Standard library only, per CLAUDE.md.
"""
import functools
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

print = functools.partial(print, flush=True)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab.roundtrip import tool_call_detail

HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
RT = Path(os.environ.get("ROUNDTRIP_DIR", r"D:\LLM-Models\roundtrip"))
OUT = Path(os.environ.get("SWEEP_OUT", r"D:\LLM-Models\roundtrip\infer-sweep.json"))

CONTEXTS = [int(x) for x in os.environ.get(
    "SWEEP_CONTEXTS", "8192,16384,32768,65536,128000").split(",")]

# Deliberately neutral filler. It carries no benchmark content and no answer
# key: a prefill probe must not be a vehicle for leaking either into a model.
FILLER = ("The quick brown fox jumps over the lazy dog near the quiet river bank. "
          "Numbers such as 1234 and 5678 appear here only to vary the tokens. ")


def post(path, payload, timeout=900):
    req = urllib.request.Request(
        HOST + path, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def run(args, timeout=300):
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                       encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def smi():
    rc, out = run(["nvidia-smi", "--query-gpu=memory.used,memory.total",
                   "--format=csv,noheader,nounits"])
    if rc != 0 or not out.strip():
        return None
    try:
        used, total = [int(round(float(x))) for x in out.strip().splitlines()[0].split(",")]
        return {"vram_used_MiB": used, "vram_total_MiB": total}
    except Exception:
        return None


def host_ram_MB():
    rc, out = run(["powershell", "-NoProfile", "-Command",
                   "$o=Get-CimInstance Win32_OperatingSystem;"
                   "'{0},{1}' -f [int]($o.FreePhysicalMemory/1024),"
                   "[int]($o.TotalVisibleMemorySize/1024)"])
    if rc != 0:
        return None
    try:
        free, total = [int(x) for x in out.strip().splitlines()[-1].split(",")]
        return {"free_MB": free, "total_MB": total}
    except Exception:
        return None


def ps_row(tag):
    """Read Ollama's own view: resident size and the CPU/GPU split."""
    rc, out = run(["ollama", "ps"])
    for line in out.splitlines():
        if line.startswith(tag.split(":")[0]) and tag in line:
            # PROCESSOR is either '100% GPU' or e.g. '27%/73% CPU/GPU'.
            m = re.search(r"(\d+)%/(\d+)%\s+CPU/GPU", line)
            if m:
                return {"raw": line.strip(), "cpu_pct": int(m.group(1)),
                        "gpu_pct": int(m.group(2)), "fully_on_gpu": False}
            m = re.search(r"(\d+)%\s+GPU", line)
            if m:
                return {"raw": line.strip(), "cpu_pct": 0,
                        "gpu_pct": int(m.group(1)),
                        "fully_on_gpu": int(m.group(1)) == 100}
            return {"raw": line.strip(), "cpu_pct": None, "gpu_pct": None,
                    "fully_on_gpu": None}
    return None


def unload(tag):
    run(["ollama", "stop", tag])


def rate(count, duration_ns):
    if not count or not duration_ns:
        return None
    return round(count / (duration_ns / 1e9), 1)


def measure(tag, num_ctx, prefill_tokens, reference):
    """One (tag, context) cell. Returns None if the model refused to load."""
    unload(tag)
    base = smi()
    opts = {"num_ctx": num_ctx, "temperature": 0, "top_k": 1, "top_p": 1,
            "seed": 20261203}

    # Force the load at this context. The KV cache is allocated now, so the
    # split this produces is the answer about whether the context fits.
    try:
        post("/api/generate", {"model": tag, "prompt": "hi", "raw": True,
                               "stream": False,
                               "options": dict(opts, num_predict=1)})
    except Exception as e:
        return {"num_ctx": num_ctx, "loaded": False,
                "error": f"{type(e).__name__}: {e}"}

    placement = ps_row(tag)
    after = smi()
    ram = host_ram_MB()

    # Prefill and generation throughput from one longer request.
    reps = max(1, prefill_tokens // 24)
    prompt = FILLER * reps
    try:
        r = post("/api/generate", {"model": tag, "prompt": prompt, "raw": True,
                                   "stream": False,
                                   "options": dict(opts, num_predict=64)})
    except Exception as e:
        return {"num_ctx": num_ctx, "loaded": True, "placement": placement,
                "vram": after, "throughput_error": f"{type(e).__name__}: {e}"}

    cell = {
        "num_ctx": num_ctx,
        "loaded": True,
        "placement": placement,
        "vram_before_load_MiB": (base or {}).get("vram_used_MiB"),
        "vram_after_load_MiB": (after or {}).get("vram_used_MiB"),
        "vram_total_MiB": (after or {}).get("vram_total_MiB"),
        "host_ram": ram,
        "prefill_tokens": r.get("prompt_eval_count"),
        "prefill_tok_per_s": rate(r.get("prompt_eval_count"),
                                  r.get("prompt_eval_duration")),
        "gen_tokens": r.get("eval_count"),
        "gen_tok_per_s": rate(r.get("eval_count"), r.get("eval_duration")),
        "load_duration_s": round((r.get("load_duration") or 0) / 1e9, 1),
    }

    # Tool-call fidelity, checked at every level rather than assumed from the
    # F16 result.
    tools_prompt = (reference or {}).get("rendered_with_tools")
    if tools_prompt:
        try:
            t = post("/api/generate", {"model": tag, "prompt": tools_prompt,
                                       "raw": True, "stream": False,
                                       "options": dict(opts, num_predict=96)})
            text = t.get("response") or ""
            if t.get("done_reason") == "stop" and not text.endswith("<|im_end|>"):
                text += "<|im_end|>"
            ref_text = (reference or {}).get("generation_with_tools")
            cell["tool_call"] = {
                "text": text,
                "detail": tool_call_detail(text),
                "exact_match_vs_f16": (text == ref_text),
                "structure_match_vs_f16": (
                    tool_call_detail(text) == tool_call_detail(ref_text or "")),
            }
        except Exception as e:
            cell["tool_call"] = {"error": f"{type(e).__name__}: {e}"}
    return cell


def main():
    tags = (os.environ.get("SWEEP_TAGS") or "").split(",")
    tags = [t.strip() for t in tags if t.strip()]
    if not tags:
        print("set SWEEP_TAGS to a comma-separated list of ollama tags")
        return 2

    hf = json.loads((RT / "hf-side.json").read_text(encoding="utf-8"))
    reference = {
        "rendered_with_tools": (hf.get("rendered") or {}).get("with_tools"),
        "generation_with_tools": (hf.get("generations") or {}).get("with_tools"),
    }

    results = {"host": HOST, "contexts_requested": CONTEXTS, "models": {}}
    for tag in tags:
        print("=" * 66)
        print(f"MODEL {tag}")
        print("=" * 66)
        cells = []
        for ctx in CONTEXTS:
            print(f"  -- num_ctx={ctx} ...")
            cell = measure(tag, ctx, prefill_tokens=2000, reference=reference)
            cells.append(cell)
            p = cell.get("placement") or {}
            if not cell.get("loaded"):
                print(f"     did not load: {cell.get('error')}")
                print("     stopping escalation for this model")
                break
            tc = cell.get("tool_call") or {}
            print(f"     placement={p.get('raw')}")
            print(f"     vram {cell.get('vram_before_load_MiB')} -> "
                  f"{cell.get('vram_after_load_MiB')} / {cell.get('vram_total_MiB')} MiB")
            print(f"     prefill {cell.get('prefill_tok_per_s')} tok/s "
                  f"({cell.get('prefill_tokens')} tokens), "
                  f"gen {cell.get('gen_tok_per_s')} tok/s")
            print(f"     tool_call exact={tc.get('exact_match_vs_f16')} "
                  f"structure={tc.get('structure_match_vs_f16')}")
            if p.get("fully_on_gpu") is False:
                print("     SPILLED to CPU -- stopping escalation for this model")
                break
        unload(tag)
        fully = [c for c in cells if (c.get("placement") or {}).get("fully_on_gpu")]
        results["models"][tag] = {
            "cells": cells,
            "max_ctx_fully_on_gpu": max((c["num_ctx"] for c in fully), default=None),
        }
        print(f"  => max context fully on GPU: "
              f"{results['models'][tag]['max_ctx_fully_on_gpu']}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nwrote={OUT}")
    return 0


sys.exit(main())
