"""Read the converted GGUF's own metadata: the cheap half of the stage 3 verdict.

Three of the four comparisons need no inference at all, because the GGUF carries
them as metadata: the special token ids, the vocabulary, and the chat template.
Reading them straight out of the file is both exact and free, and it localises a
failure -- if the template is already gone here, no amount of generating will
tell us anything more.

The generations and the tool-call format do need an engine, and those come from
Ollama separately, through the deployment path that actually matters.

Memory-maps the file; it does not load 17.9 GB.
"""
import json
import os
import sys
from pathlib import Path

GGUF = Path(os.environ["GGUF_PATH"])
OUT = Path(os.environ.get("GGUF_SIDE_OUT", "/mnt/d/LLM-Models/roundtrip/gguf-metadata.json"))


def main():
    from gguf import GGUFReader

    r = GGUFReader(str(GGUF), "r")

    def field(name):
        f = r.fields.get(name)
        if f is None:
            return None
        try:
            return f.contents()
        except Exception:
            return None

    tokens = r.fields.get("tokenizer.ggml.tokens")
    n_tokens = len(tokens.data) if tokens is not None else None

    info = {
        "gguf_path": str(GGUF),
        "gguf_bytes": GGUF.stat().st_size,
        "architecture": field("general.architecture"),
        "name": field("general.name"),
        "file_type": field("general.file_type"),
        "n_tensors": len(r.tensors),
        "tokenizer": {
            # The GGUF records a token list, not a "vocab_size" scalar. Its
            # length is the comparable quantity.
            "vocab_size": n_tokens,
            "model": field("tokenizer.ggml.model"),
            "eos_token_id": field("tokenizer.ggml.eos_token_id"),
            "bos_token_id": field("tokenizer.ggml.bos_token_id"),
            "pad_token_id": field("tokenizer.ggml.padding_token_id"),
            "add_bos_token": field("tokenizer.ggml.add_bos_token"),
            "add_eos_token": field("tokenizer.ggml.add_eos_token"),
            "n_merges": len(r.fields["tokenizer.ggml.merges"].data)
                        if "tokenizer.ggml.merges" in r.fields else None,
        },
        "chat_template": field("tokenizer.chat_template"),
        "context_length": field(f"{field('general.architecture')}.context_length"),
        "block_count": field(f"{field('general.architecture')}.block_count"),
        "embedding_length": field(f"{field('general.architecture')}.embedding_length"),
    }

    # Which tensors survived. The source had 760; a text-only GGUF is expected
    # to carry the text tower alone, and saying so explicitly keeps that from
    # looking like loss.
    names = [t.name for t in r.tensors]
    info["tensor_sample"] = names[:3] + ["..."] + names[-3:]
    info["has_vision_tensors"] = any("vision" in n or "visual" in n for n in names)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")

    t = info["tokenizer"]
    print(f"architecture={info['architecture']}  n_tensors={info['n_tensors']}")
    print(f"vocab_tokens={t['vocab_size']}  merges={t['n_merges']}  model={t['model']}")
    print(f"eos={t['eos_token_id']}  bos={t['bos_token_id']}  pad={t['pad_token_id']}")
    print(f"add_bos={t['add_bos_token']}  add_eos={t['add_eos_token']}")
    print(f"chat_template_present={info['chat_template'] is not None} "
          f"bytes={len(info['chat_template']) if info['chat_template'] else 0}")
    print(f"context_length={info['context_length']} block_count={info['block_count']} "
          f"embedding_length={info['embedding_length']}")
    print(f"has_vision_tensors={info['has_vision_tensors']}")
    print(f"wrote={OUT}")
    return 0


sys.exit(main())
