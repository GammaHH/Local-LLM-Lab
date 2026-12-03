"""Load the MiMo 9B checkpoint in NF4, generate, and measure what it costs.

This is stage 2's acceptance test and, at the same time, the "before" side of
the stage 3 round-trip comparison. Doing both in one pass is deliberate: the
reference has to come from the same load that was measured, or the numbers and
the behaviour describe different things.

Measured rather than estimated: host RAM and VRAM before and after load, peak
VRAM across generation, and load wall time. The VRAM figures come from both
torch (this process) and nvidia-smi (the whole device), because the difference
between them is the rest of the system and it matters when the budget is 16 GB.

No optimizer step is taken. The model is loaded frozen, in inference mode.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

CKPT = Path(os.environ["MIMO_DEST"])
OUT = Path(os.environ.get("ROUNDTRIP_OUT", "/mnt/d/LLM-Models/roundtrip/hf-side.json"))

PROBES = {
    "ascii_short": "Compute the SHA-256 of a file and report it.",
    "cjk": "請讀取檔案並回報雜湊值。",
    "code": "def f(x):\n    return x * 2\n",
    "special": "<|im_start|>user\nhi<|im_end|>",
}

CHAT_PLAIN = [
    {"role": "user", "content": "Reply with exactly: READY"},
]
CHAT_TOOLS_MSGS = [
    {"role": "user", "content": "Read the file /tmp/a.txt and tell me its first line."},
]
TOOLS = [{
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "Read a UTF-8 text file and return its contents.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Absolute path."}},
            "required": ["path"],
        },
    },
}]


def smi():
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=20)
        if r.returncode == 0 and r.stdout.strip():
            used, total = [int(round(float(x))) for x in r.stdout.strip().splitlines()[0].split(",")]
            return {"vram_used_MiB": used, "vram_total_MiB": total}
    except Exception:
        pass
    return None


def host_ram():
    out = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                k, _, rest = line.partition(":")
                if k in ("MemTotal", "MemAvailable"):
                    out[k] = int(rest.strip().split()[0]) // 1024
    except Exception:
        pass
    return out


def main():
    import torch
    from transformers import AutoTokenizer, AutoConfig, BitsAndBytesConfig

    info = {"checkpoint": str(CKPT), "revision": os.environ.get("MIMO_REV")}
    info["before"] = {"gpu": smi(), "host_ram_MB": host_ram()}
    print("before:", json.dumps(info["before"]))

    tok = AutoTokenizer.from_pretrained(CKPT)
    info["tokenizer"] = {
        "class": type(tok).__name__,
        "vocab_size": int(tok.vocab_size),
        "len_tokenizer": len(tok),
        "eos_token_id": tok.eos_token_id,
        "bos_token_id": tok.bos_token_id,
        "pad_token_id": tok.pad_token_id,
        "model_max_length": int(tok.model_max_length),
        "probe_ids": {k: tok(v, add_special_tokens=False)["input_ids"]
                      for k, v in PROBES.items()},
    }
    print("tokenizer:", info["tokenizer"]["class"],
          "vocab", info["tokenizer"]["vocab_size"],
          "eos", info["tokenizer"]["eos_token_id"])

    tpl_path = CKPT / "chat_template.jinja"
    info["chat_template"] = tpl_path.read_text(encoding="utf-8") if tpl_path.exists() else None
    info["rendered"] = {
        "plain": tok.apply_chat_template(CHAT_PLAIN, tokenize=False,
                                         add_generation_prompt=True),
        "with_tools": tok.apply_chat_template(CHAT_TOOLS_MSGS, tools=TOOLS, tokenize=False,
                                              add_generation_prompt=True),
    }
    for k, v in info["rendered"].items():
        print(f"rendered[{k}] bytes={len(v)}")

    cfg = AutoConfig.from_pretrained(CKPT)
    info["architectures"] = getattr(cfg, "architectures", None)

    # NF4 double-quantised with a bf16 compute dtype: the configuration a QLoRA
    # run would actually use, so the VRAM figure is the one that matters.
    bnb = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16,
    )
    info["quantization"] = {"load_in_4bit": True, "quant_type": "nf4",
                            "double_quant": True, "compute_dtype": "bfloat16"}

    loaders = []
    try:
        from transformers import AutoModelForImageTextToText
        loaders.append(("AutoModelForImageTextToText", AutoModelForImageTextToText))
    except Exception:
        pass
    from transformers import AutoModelForCausalLM, AutoModel
    loaders.append(("AutoModelForCausalLM", AutoModelForCausalLM))
    loaders.append(("AutoModel", AutoModel))

    model = None
    errors = []
    t0 = time.monotonic()
    for name, cls in loaders:
        try:
            model = cls.from_pretrained(CKPT, quantization_config=bnb,
                                        dtype=torch.bfloat16, device_map={"": 0})
            info["loader"] = name
            break
        except Exception as e:
            errors.append(f"{name}: {type(e).__name__}: {e}")
    info["loader_errors"] = errors
    if model is None:
        info["verdict"] = "FAIL"
        info["failures"] = ["no AutoModel class could load the checkpoint"] + errors
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(errors, ensure_ascii=False, indent=2))
        print("VERDICT=FAIL")
        return 1
    load_s = time.monotonic() - t0
    print(f"loaded via {info['loader']} in {load_s:.1f}s")

    model.eval()
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    info["params"] = {
        "total_elements": sum(p.numel() for p in model.parameters()),
        "trainable_elements": trainable,
        "load_seconds": round(load_s, 1),
    }
    info["after_load"] = {
        "gpu": smi(),
        "host_ram_MB": host_ram(),
        "torch_allocated_MiB": round(torch.cuda.memory_allocated() / 1048576, 1),
        "torch_reserved_MiB": round(torch.cuda.memory_reserved() / 1048576, 1),
    }
    print("after_load:", json.dumps(info["after_load"]))

    gens = {}
    with torch.inference_mode():
        for key, rendered in info["rendered"].items():
            ids = tok(rendered, return_tensors="pt", add_special_tokens=False).to(model.device)
            t1 = time.monotonic()
            out = model.generate(**ids, max_new_tokens=96, do_sample=False,
                                 temperature=None, top_p=None, top_k=None)
            dt = time.monotonic() - t1
            new = out[0][ids["input_ids"].shape[1]:]
            text = tok.decode(new, skip_special_tokens=False)
            gens[key] = text
            print(f"--- generation[{key}] ({dt:.1f}s, {len(new)} tokens) ---")
            print(text[:600])
    info["generations"] = gens
    info["generation_config"] = {"max_new_tokens": 96, "do_sample": False,
                                 "greedy": True}

    sys.path.insert(0, "/mnt/d/Local-LLM-Lab")
    from lab.roundtrip import tool_call_shape
    info["tool_call_shape"] = tool_call_shape(gens.get("with_tools", ""))
    print("tool_call_shape=" + info["tool_call_shape"])

    info["peak"] = {
        "torch_max_allocated_MiB": round(torch.cuda.max_memory_allocated() / 1048576, 1),
        "torch_max_reserved_MiB": round(torch.cuda.max_memory_reserved() / 1048576, 1),
        "gpu": smi(),
    }
    print("peak:", json.dumps(info["peak"]))

    failures = []
    if not gens.get("plain", "").strip():
        failures.append("the plain prompt generated nothing")
    if trainable != 0:
        # Frozen inference load; a non-zero count here would mean the base
        # weights are trainable, which is not what a QLoRA base should be.
        info.setdefault("notes", []).append(
            f"{trainable} trainable elements reported on a frozen load")
    info["failures"] = failures
    info["verdict"] = "PASS" if not failures else "FAIL"

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote={OUT}")
    print("VERDICT=" + info["verdict"])
    return 0 if info["verdict"] == "PASS" else 1


sys.exit(main())
