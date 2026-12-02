"""Verify that CUDA tensor execution actually works on this GPU.

`torch.cuda.is_available()` is not sufficient evidence. A wheel built without
`sm_120` kernels still reports the device as available and then fails at the
first kernel launch with "no kernel image is available for execution on the
device". The RTX 5060 Ti is Blackwell, compute capability 12.0, so this script
checks the compiled architecture list *and* runs real arithmetic whose result is
verified against a CPU reference.

Run inside the WSL venv:

    python scripts/wsl_cuda_verify.py

Prints one `key=value` per line, then `VERDICT=PASS` or `VERDICT=FAIL` with
reasons. Exit code 0 only on PASS. Allocates a few hundred MB at most and frees
it; it does not train anything.
"""

import json
import os
import platform
import sys


def main():
    out = {}
    failures = []

    out["python"] = sys.version.split()[0]
    out["platform"] = platform.platform()

    try:
        import torch
    except Exception as exc:
        print("torch_import=FAILED")
        print(f"error={exc!r}")
        print("VERDICT=FAIL")
        print("reason=torch could not be imported")
        return 1

    out["torch"] = torch.__version__
    out["torch_cuda_build"] = torch.version.cuda
    out["cudnn"] = torch.backends.cudnn.version()
    out["is_available"] = torch.cuda.is_available()

    if not torch.cuda.is_available():
        failures.append("torch.cuda.is_available() is False")
        for k, v in out.items():
            print(f"{k}={v}")
        print("VERDICT=FAIL")
        for f in failures:
            print(f"reason={f}")
        return 1

    out["device_count"] = torch.cuda.device_count()
    out["device_name"] = torch.cuda.get_device_name(0)
    capability = torch.cuda.get_device_capability(0)
    out["capability"] = f"{capability[0]}.{capability[1]}"
    out["arch_list"] = ",".join(torch.cuda.get_arch_list())
    props = torch.cuda.get_device_properties(0)
    out["total_vram_MiB"] = round(props.total_memory / 1024 / 1024)
    out["multi_processor_count"] = props.multi_processor_count

    # The decisive static check: kernels for this card's architecture must have
    # been compiled into the wheel, or sass-compatible ones must exist.
    sm_tag = f"sm_{capability[0]}{capability[1]}"
    arch_ok = sm_tag in torch.cuda.get_arch_list()
    out["arch_match"] = f"{sm_tag}:{'present' if arch_ok else 'ABSENT'}"
    if not arch_ok:
        failures.append(
            f"{sm_tag} is not in the wheel's arch list; kernels may fall back or fail"
        )

    # Real arithmetic, verified against CPU. float32 matmul is checked exactly
    # enough to catch a silently wrong kernel, not just a crash.
    try:
        torch.manual_seed(0)
        a = torch.randn(512, 512)
        b = torch.randn(512, 512)
        reference = a @ b
        got = (a.cuda() @ b.cuda()).cpu()
        torch.cuda.synchronize()
        max_err = (reference - got).abs().max().item()
        out["matmul_512_max_abs_err"] = f"{max_err:.3e}"
        if not (max_err < 1e-2):
            failures.append(f"fp32 matmul disagreed with CPU by {max_err:.3e}")
        out["matmul"] = "ran"
    except Exception as exc:
        out["matmul"] = "FAILED"
        out["matmul_error"] = repr(exc)
        failures.append(f"fp32 matmul raised {type(exc).__name__}")

    # A small integer check, the same shape as the handoff document's one-liner.
    try:
        x = torch.tensor([1, 2], device="cuda")
        out["int_sumsq"] = (x * x).sum().item()
        if out["int_sumsq"] != 5:
            failures.append("integer kernel returned the wrong value")
    except Exception as exc:
        out["int_sumsq"] = "FAILED"
        failures.append(f"integer kernel raised {type(exc).__name__}")

    # bfloat16 matters: QLoRA trains the adapter in bf16.
    try:
        c = torch.randn(256, 256, device="cuda", dtype=torch.bfloat16)
        d = (c @ c).float().sum().item()
        out["bf16_matmul"] = "ran" if d == d else "nan"  # d != d detects NaN
        if d != d:
            failures.append("bf16 matmul produced NaN")
    except Exception as exc:
        out["bf16_matmul"] = "FAILED"
        failures.append(f"bf16 matmul raised {type(exc).__name__}")

    out["bf16_supported"] = torch.cuda.is_bf16_supported()

    try:
        out["peak_alloc_MiB"] = round(torch.cuda.max_memory_allocated() / 1024 / 1024, 1)
    except Exception:
        out["peak_alloc_MiB"] = "unknown"

    del a, b, reference, got
    torch.cuda.empty_cache()

    for k, v in out.items():
        print(f"{k}={v}")

    if os.environ.get("CUDA_VERIFY_JSON"):
        print("json=" + json.dumps(out, default=str))

    if failures:
        print("VERDICT=FAIL")
        for f in failures:
            print(f"reason={f}")
        return 1
    print("VERDICT=PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
