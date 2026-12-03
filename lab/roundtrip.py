"""Compare a model before and after GGUF conversion.

Stage 3 of the pilot. The point is to learn that this architecture does not
survive conversion *before* spending a training run on it, so the verdict has
to mean something. A GGUF file existing is not evidence: a converter that drops
the chat template, renumbers a special token or loses the tool-call grammar
produces a perfectly valid file that answers differently.

Four comparisons, each able to fail on its own:

- **tokenizer** — vocabulary size and the special token ids. A renumbered EOS
  is invisible until generation refuses to stop.
- **chat template** — compared as an exact string. This model's template is
  not embedded as a Go template in the Ollama model at all; the deployed
  Modelfile delegates rendering to a named renderer, so a conversion can
  silently substitute a different one.
- **generation** — greedy, same rendered prompt, compared as text. Conversion
  to F16 rather than a quantised format is deliberate: it isolates conversion
  loss from quantisation loss, so a mismatch here means the conversion, not the
  arithmetic.
- **tool-call format** — this model emits
  `<tool_call><function=NAME>...</function></tool_call>`, not the usual Qwen
  JSON-in-`<tool_call>`. A converter or renderer that assumes the common shape
  yields a model whose tool calls cannot be parsed by whatever expects them.

Standard library only, per CLAUDE.md.
"""

import json
import re
from pathlib import Path

TOOL_CALL_OPEN = "<tool_call>"
TOOL_CALL_FUNCTION = re.compile(r"<tool_call>\s*<function=([^>]+)>", re.I)
TOOL_CALL_JSON = re.compile(r"<tool_call>\s*\{", re.I)
# Observed from a real generation, not read off the template: this model nests
# arguments as <parameter=NAME>value</parameter>. The template only showed that
# <function=...> was used, so the argument encoding had to be measured.
TOOL_CALL_PARAM = re.compile(r"<parameter=([^>]+)>(.*?)</parameter>", re.I | re.S)


def tool_call_shape(text):
    """Classify how a model expressed a tool call.

    Returns one of 'function_xml', 'json', 'none', or 'unparsed' -- the last
    meaning a tool_call marker is present in a form neither pattern matches,
    which is a failure worth distinguishing from no call at all.
    """
    if TOOL_CALL_FUNCTION.search(text or ""):
        return "function_xml"
    if TOOL_CALL_JSON.search(text or ""):
        return "json"
    if TOOL_CALL_OPEN.lower() in (text or "").lower():
        return "unparsed"
    return "none"


def tool_call_detail(text):
    """Extract the function name and argument encoding of a tool call.

    The shape alone is too coarse. A conversion could keep `<function=...>`
    and lose the `<parameter=...>` nesting, or rename the function, and the
    shape check would still pass while nothing downstream could parse the call.
    """
    text = text or ""
    m = TOOL_CALL_FUNCTION.search(text)
    params = TOOL_CALL_PARAM.findall(text)
    return {
        "shape": tool_call_shape(text),
        "function_name": m.group(1) if m else None,
        "argument_style": ("parameter_tags" if params else
                           ("json_object" if TOOL_CALL_JSON.search(text) else None)),
        "argument_names": sorted(n for n, _ in params),
    }


def _cmp(name, before, after, note=None):
    return {"check": name, "before": before, "after": after,
            "match": before == after, "note": note}


def compare(before, after, generation_tolerance=0.0):
    """Compare two side records and return the verdict.

    `generation_tolerance` is the fraction of generated characters allowed to
    differ. It defaults to 0: for an F16 conversion of the same weights with
    greedy decoding, any difference is a finding, not noise. Raise it only
    deliberately, and the value used is recorded in the result.
    """
    checks = []

    bt, at = before.get("tokenizer", {}), after.get("tokenizer", {})

    # Vocabulary size needs care, because the two sides naturally report
    # different quantities and comparing them naively fails a healthy model.
    # A transformers tokenizer's `vocab_size` excludes added tokens; `len(tok)`
    # includes them; and the GGUF carries a token list as wide as the embedding
    # table, which is padded larger than either. Three real numbers.
    #
    # So compare like with like: the GGUF's token list against the model's
    # embedding width, exactly. And separately require that the token list
    # covers every id the tokenizer can emit -- a narrower list would mean some
    # token has no embedding, which is real breakage rather than bookkeeping.
    b_embed = bt.get("embedding_vocab_size")
    a_embed = at.get("vocab_size")
    if b_embed is not None and a_embed is not None:
        checks.append(_cmp("tokenizer.embedding_vocab_size", b_embed, a_embed,
                           "GGUF token-list length vs the model's embedding width"))
        b_len = bt.get("len_tokenizer")
        if b_len is not None:
            checks.append({
                "check": "tokenizer.covers_all_token_ids",
                "before": b_len, "after": a_embed,
                "match": a_embed >= b_len,
                "note": ("every id the tokenizer can emit must have an embedding; "
                         f"tokenizer length {b_len} vs token list {a_embed}"),
            })
    else:
        # Both sides report the same kind of number, or one is missing: compare
        # directly rather than silently skipping the check.
        checks.append(_cmp("tokenizer.vocab_size", bt.get("vocab_size"), at.get("vocab_size")))

    for key in ("eos_token_id", "bos_token_id", "pad_token_id"):
        checks.append(_cmp(f"tokenizer.{key}", bt.get(key), at.get(key)))

    # Token ids per probe where both sides can produce them; counts otherwise.
    for probe, b_ids in sorted((bt.get("probe_ids") or {}).items()):
        a_ids = (at.get("probe_ids") or {}).get(probe)
        if a_ids is not None:
            checks.append(_cmp(f"tokenizer.ids[{probe}]", b_ids, a_ids))
        else:
            a_n = (at.get("probe_counts") or {}).get(probe)
            checks.append(_cmp(f"tokenizer.count[{probe}]", len(b_ids), a_n,
                               "the GGUF side reports a token count, not ids"))

    bc, ac = before.get("chat_template"), after.get("chat_template")
    checks.append(_cmp("chat_template.exact", bc, ac,
                       None if bc == ac else "templates differ; see rendered prompts"))
    br, ar = before.get("rendered") or {}, after.get("rendered") or {}
    for k in sorted(set(br) | set(ar)):
        checks.append(_cmp(f"rendered[{k}]", br.get(k), ar.get(k)))

    bg, ag = before.get("generations") or {}, after.get("generations") or {}
    for k in sorted(set(bg) | set(ag)):
        b, a = bg.get(k), ag.get(k)
        if b is None or a is None:
            checks.append(_cmp(f"generation[{k}]", b, a, "one side produced nothing"))
            continue
        if generation_tolerance <= 0:
            checks.append(_cmp(f"generation[{k}]", b, a))
        else:
            diff = _char_diff_ratio(b, a)
            checks.append({"check": f"generation[{k}]", "before": b, "after": a,
                           "match": diff <= generation_tolerance,
                           "note": f"char diff ratio {diff:.4f} vs tolerance {generation_tolerance}"})

    bs = before.get("tool_call_shape")
    as_ = after.get("tool_call_shape")
    checks.append(_cmp("tool_call.shape", bs, as_))
    if bs == "function_xml" and as_ != "function_xml":
        checks[-1]["note"] = ("the model's own format is <tool_call><function=...>; "
                              "the converted side no longer produces it")

    # The shape alone is too coarse: a conversion can keep the <function=...>
    # wrapper and lose the <parameter=NAME> nesting, and nothing downstream
    # would parse the call. Compare the detail where both sides supply it.
    bd = before.get("tool_call_detail") or (
        tool_call_detail(before.get("generations", {}).get("with_tools", ""))
        if (before.get("generations") or {}).get("with_tools") else None)
    ad = after.get("tool_call_detail") or (
        tool_call_detail(after.get("generations", {}).get("with_tools", ""))
        if (after.get("generations") or {}).get("with_tools") else None)
    if bd and ad:
        for key in ("function_name", "argument_style", "argument_names"):
            checks.append(_cmp(f"tool_call.{key}", bd.get(key), ad.get(key)))

    failed = [c for c in checks if not c["match"]]
    # A conversion is PASS only when every check matched. There is no partial
    # credit here: each of these differences changes answers.
    verdict = "PASS" if not failed else "FAIL"
    return {
        "verdict": verdict,
        "checks": checks,
        "failed": [c["check"] for c in failed],
        "generation_tolerance": generation_tolerance,
        "summary": f"{len(checks) - len(failed)}/{len(checks)} checks matched",
    }


def _char_diff_ratio(a, b):
    import difflib
    sm = difflib.SequenceMatcher(None, a, b)
    return 1.0 - sm.ratio()


def load_side(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def compare_files(before_path, after_path, generation_tolerance=0.0):
    return compare(load_side(before_path), load_side(after_path),
                   generation_tolerance=generation_tolerance)
