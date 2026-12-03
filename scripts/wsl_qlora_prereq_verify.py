"""Verify the QLoRA stack can actually do its job on this GPU.

Not a version check. bitsandbytes ships its own CUDA kernels, so a wheel that
imports cleanly can still have no `sm_120` code and fail at the first 4-bit
matmul. The same reasoning that rejected `torch.cuda.is_available()` as
evidence applies here: run the operation and check the numbers.

Exit 0 only on VERDICT=PASS.
"""
import json
import os
import sys
import traceback

failures = []
info = {}


def record(key, value):
    info[key] = value
    print(f"{key}={value}")


def main():
    import torch
    record("torch", torch.__version__)
    record("cuda_available", torch.cuda.is_available())
    if not torch.cuda.is_available():
        failures.append("no CUDA device")
        return
    cap = torch.cuda.get_device_capability()
    record("capability", f"{cap[0]}.{cap[1]}")

    # ---- bitsandbytes: import, then actually quantise and multiply
    try:
        import bitsandbytes as bnb
        record("bitsandbytes", bnb.__version__)
    except Exception as e:
        failures.append(f"bitsandbytes import failed: {e}")
        return

    try:
        from bitsandbytes.nn import Linear4bit
        torch.manual_seed(0)
        lin = torch.nn.Linear(512, 512, bias=False, dtype=torch.float16)
        ref_w = lin.weight.data.clone().float()
        q = Linear4bit(512, 512, bias=False, compute_dtype=torch.bfloat16,
                       quant_type="nf4")
        q.weight = bnb.nn.Params4bit(lin.weight.data, requires_grad=False,
                                     quant_type="nf4")
        q = q.cuda()
        x = torch.randn(8, 512, dtype=torch.bfloat16, device="cuda")
        out = q(x)
        record("nf4_out_shape", tuple(out.shape))
        record("nf4_out_finite", bool(torch.isfinite(out).all().item()))
        if not torch.isfinite(out).all().item():
            failures.append("NF4 matmul produced non-finite values")

        # NF4 is lossy, so this is a correlation check, not an equality check.
        # A kernel that silently returns garbage decorrelates completely; one
        # that works stays well above 0.9 against the fp32 reference.
        ref = (x.float() @ ref_w.t().cuda())
        a = out.float().flatten()
        b = ref.flatten()
        corr = torch.corrcoef(torch.stack([a, b]))[0, 1].item()
        record("nf4_vs_fp32_correlation", round(corr, 6))
        if not (corr > 0.9):
            failures.append(f"NF4 output decorrelated from the fp32 reference: {corr}")
    except Exception as e:
        failures.append(f"NF4 path raised: {type(e).__name__}: {e}")
        traceback.print_exc()

    # ---- bf16 LoRA-shaped backward pass, adapter only (no base-model grads)
    try:
        import torch.nn as nn
        base = nn.Linear(512, 512, bias=False, dtype=torch.bfloat16, device="cuda")
        base.weight.requires_grad_(False)
        a = nn.Linear(512, 16, bias=False, dtype=torch.bfloat16, device="cuda")
        b = nn.Linear(16, 512, bias=False, dtype=torch.bfloat16, device="cuda")
        x = torch.randn(4, 512, dtype=torch.bfloat16, device="cuda")
        y = base(x) + b(a(x))
        y.sum().backward()
        record("adapter_grad_present", a.weight.grad is not None)
        record("adapter_grad_finite", bool(torch.isfinite(a.weight.grad).all().item()))
        record("base_grad_is_none", base.weight.grad is None)
        if a.weight.grad is None or not torch.isfinite(a.weight.grad).all().item():
            failures.append("adapter gradient missing or non-finite")
        if base.weight.grad is not None:
            failures.append("base weights received a gradient; they must stay frozen")
    except Exception as e:
        failures.append(f"adapter backward raised: {type(e).__name__}: {e}")

    # ---- peft and transformers can see the real architecture
    try:
        import peft
        record("peft", peft.__version__)
        from peft import LoraConfig
        LoraConfig(r=16, lora_alpha=32, target_modules=["q_proj", "v_proj"],
                   lora_dropout=0.05, task_type="CAUSAL_LM")
        record("lora_config", "constructed")
    except Exception as e:
        failures.append(f"peft failed: {type(e).__name__}: {e}")

    try:
        import transformers
        record("transformers", transformers.__version__)
        from transformers import AutoConfig
        repo = os.environ.get("MIMO_REPO", "XiaomiMiMo/MiMo-V2.6-Distill-Qwen-9B")
        rev = os.environ.get("MIMO_REV")
        cfg = AutoConfig.from_pretrained(repo, revision=rev)
        record("config_class", type(cfg).__name__)
        record("architectures", getattr(cfg, "architectures", None))
        txt = getattr(cfg, "text_config", None)
        if txt is not None:
            record("text_layers", getattr(txt, "num_hidden_layers", None))
            record("text_hidden", getattr(txt, "hidden_size", None))
        # The architecture must be one this transformers build can instantiate,
        # or QLoRA stops before it starts.
        from transformers import AutoModelForCausalLM  # noqa: F401
        import transformers.models as _m  # noqa: F401
        arch = (getattr(cfg, "architectures", None) or [None])[0]
        has = arch is not None and hasattr(transformers, arch)
        record("architecture_class_importable", has)
        if not has:
            failures.append(f"transformers {transformers.__version__} does not expose {arch}")
    except Exception as e:
        failures.append(f"transformers/config failed: {type(e).__name__}: {e}")
        traceback.print_exc()

    record("peak_alloc_MiB", round(torch.cuda.max_memory_allocated() / 1024 / 1024, 1))


main()
print("failures=" + json.dumps(failures, ensure_ascii=False))
verdict = "PASS" if not failures else "FAIL"
print(f"VERDICT={verdict}")
sys.exit(0 if verdict == "PASS" else 1)
