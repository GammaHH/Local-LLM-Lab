"""Assemble the stage 3 verdict from the three captures and compare.

The "after" side is deliberately built from two sources, because the two halves
answer different questions and a single source could hide a failure in the
other:

- `gguf-metadata.json`  -- what the converted file *claims*: token list,
  special ids, chat template. Read straight from the file.
- `ollama-side.json`    -- what the deployed engine actually *does* with it:
  token counts, greedy generations, tool-call format.

The "before" side is enriched with the model's embedding width from config.json,
so the GGUF's token-list length is compared against the quantity it actually
corresponds to rather than against the tokenizer's narrower vocab_size.

Standard library only.
"""
import glob
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab.roundtrip import compare

RT = Path(os.environ.get("ROUNDTRIP_DIR", r"D:\LLM-Models\roundtrip"))
CKPT_GLOB = os.environ.get(
    "CKPT_GLOB", r"D:\LLM-Models\checkpoints\*\config.json")
OUT = Path(os.environ.get("VERDICT_OUT", r"D:\LLM-Models\roundtrip\verdict.json"))


def main():
    hf = json.loads((RT / "hf-side.json").read_text(encoding="utf-8"))
    gg = json.loads((RT / "gguf-metadata.json").read_text(encoding="utf-8"))
    ol = json.loads((RT / "ollama-side.json").read_text(encoding="utf-8"))

    # The embedding width, so the vocab comparison compares like with like.
    cfgs = glob.glob(CKPT_GLOB)
    embed = None
    if cfgs:
        cfg = json.loads(Path(cfgs[0]).read_text(encoding="utf-8"))
        embed = (cfg.get("text_config") or {}).get("vocab_size")
    before = dict(hf)
    before["tokenizer"] = dict(hf.get("tokenizer") or {})
    before["tokenizer"]["embedding_vocab_size"] = embed

    after = {
        "tokenizer": {
            "vocab_size": (gg.get("tokenizer") or {}).get("vocab_size"),
            "eos_token_id": (gg.get("tokenizer") or {}).get("eos_token_id"),
            "bos_token_id": (gg.get("tokenizer") or {}).get("bos_token_id"),
            "pad_token_id": (gg.get("tokenizer") or {}).get("pad_token_id"),
            "probe_counts": (ol.get("tokenizer") or {}).get("probe_counts"),
        },
        "chat_template": gg.get("chat_template"),
        # The rendered prompts are the inputs, identical by construction: they
        # were sent to Ollama in raw mode exactly as the HF side rendered them.
        # Comparing them against themselves would be a check that cannot fail,
        # so they are omitted rather than used to pad the score.
        "generations": ol.get("generations"),
        "tool_call_shape": ol.get("tool_call_shape"),
        "tool_call_detail": ol.get("tool_call_detail"),
    }
    before.pop("rendered", None)

    result = compare(before, after)
    result["sides"] = {
        "before": "HF transformers, NF4, AutoModelForImageTextToText",
        "after": f"GGUF F16 via Ollama tag {ol.get('model')}",
    }
    result["context"] = {
        "gguf_n_tensors": gg.get("n_tensors"),
        "gguf_block_count_metadata": gg.get("block_count"),
        "gguf_has_vision_tensors": gg.get("has_vision_tensors"),
        "ollama_loads": ol.get("loads"),
        "ollama_normalisations": ol.get("normalisations"),
        "ollama_stop_reason": ol.get("stop_reason"),
        "renderer_path": ol.get("renderer_path"),
    }

    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=" * 62)
    print(f"STAGE 3 ROUND-TRIP: {result['verdict']}   ({result['summary']})")
    print("=" * 62)
    for c in result["checks"]:
        mark = "ok  " if c["match"] else "FAIL"
        b, a = repr(c["before"]), repr(c["after"])
        if len(b) > 72 or len(a) > 72:
            same = "identical" if c["match"] else "differ"
            print(f"  {mark} {c['check']}: {same} "
                  f"(before {len(str(c['before']))} chars, after {len(str(c['after']))} chars)")
        else:
            print(f"  {mark} {c['check']}: {b} -> {a}")
        if c.get("note") and not c["match"]:
            print(f"       note: {c['note']}")
    print(f"\nwrote={OUT}")
    return 0 if result["verdict"] == "PASS" else 1


sys.exit(main())
