import re

_FENCE = re.compile(r"```[ \t]*([A-Za-z0-9_+-]*)[^\n]*\n(.*?)```", re.DOTALL)
_JS_LANGS = {"", "js", "javascript", "node", "cjs", "mjs", "jsx"}


def extract_code(text, export_names=()):
    """Return the most plausible JavaScript solution from a model reply, or None.

    Preference: the last JS fenced block that mentions module.exports and every
    required export name; then the last JS block mentioning module.exports;
    then the last JS block. Thinking traces are never passed in here."""
    if not text:
        return None
    blocks = [(lang.lower(), body) for lang, body in _FENCE.findall(text)]
    js = [b for lang, b in blocks if lang in _JS_LANGS]
    if not js:
        return None

    def mentions_all(b):
        return "module.exports" in b and all(n in b for n in export_names)

    for pick in (mentions_all, lambda b: "module.exports" in b, lambda b: True):
        cands = [b for b in js if pick(b)]
        if cands:
            return cands[-1].strip() + "\n"
    return None
