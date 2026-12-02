"""Read a GGUF file's metadata key/value header and print selected keys.

Standard library only. Reads the header only: it never loads tensor data, so it
is cheap even on a 10 GB blob and it never modifies the file.

Why this exists: the Ollama model `awakenedsniper78/qwen3.8-coder:latest`
declares no license and no provenance through `ollama show`. The GGUF header is
the only local record of what it was converted from, which the QLoRA
feasibility work needs in order to find a trainable checkpoint.

    python -I scripts/gguf_meta.py <path-to.gguf> [key-substring ...]

With no key filters, prints every scalar key. Array values are summarised by
type and length rather than printed, so a 150k-entry tokenizer vocabulary does
not land in the output.
"""

import struct
import sys

# GGUF value type tags, from the format specification.
(UINT8, INT8, UINT16, INT16, UINT32, INT32, FLOAT32, BOOL, STRING, ARRAY,
 UINT64, INT64, FLOAT64) = range(13)

_FIXED = {
    UINT8: ("<B", 1), INT8: ("<b", 1), UINT16: ("<H", 2), INT16: ("<h", 2),
    UINT32: ("<I", 4), INT32: ("<i", 4), FLOAT32: ("<f", 4), BOOL: ("<?", 1),
    UINT64: ("<Q", 8), INT64: ("<q", 8), FLOAT64: ("<d", 8),
}


class Reader:
    def __init__(self, fh):
        self.fh = fh

    def raw(self, n):
        b = self.fh.read(n)
        if len(b) != n:
            raise EOFError("truncated GGUF header")
        return b

    def fixed(self, tag):
        fmt, size = _FIXED[tag]
        return struct.unpack(fmt, self.raw(size))[0]

    def string(self):
        n = self.fixed(UINT64)
        if n > 1 << 20:
            raise ValueError(f"implausible string length {n}")
        return self.raw(n).decode("utf-8", "replace")

    def value(self, tag):
        if tag in _FIXED:
            return self.fixed(tag)
        if tag == STRING:
            return self.string()
        if tag == ARRAY:
            item = self.fixed(UINT32)
            count = self.fixed(UINT64)
            if item == STRING:
                # Skip the payload without materialising it.
                for _ in range(count):
                    self.raw(self.fixed(UINT64))
            elif item in _FIXED:
                self.raw(_FIXED[item][1] * count)
            else:
                raise ValueError(f"nested array item type {item}")
            return f"<array type={item} len={count}>"
        raise ValueError(f"unknown GGUF value type {tag}")


def read_metadata(path):
    with open(path, "rb") as fh:
        r = Reader(fh)
        if r.raw(4) != b"GGUF":
            raise ValueError("not a GGUF file")
        version = r.fixed(UINT32)
        tensor_count = r.fixed(UINT64)
        kv_count = r.fixed(UINT64)
        if kv_count > 10000:
            raise ValueError(f"implausible metadata count {kv_count}")
        meta = {}
        for _ in range(kv_count):
            key = r.string()
            meta[key] = r.value(r.fixed(UINT32))
    return version, tensor_count, meta


def main(argv):
    if len(argv) < 2:
        raise SystemExit(__doc__)
    path, filters = argv[1], [f.lower() for f in argv[2:]]
    version, tensor_count, meta = read_metadata(path)
    print(f"gguf_version={version} tensor_count={tensor_count} kv_count={len(meta)}")
    for key, value in meta.items():
        if filters and not any(f in key.lower() for f in filters):
            continue
        print(f"{key}={value}")


if __name__ == "__main__":
    main(sys.argv)
