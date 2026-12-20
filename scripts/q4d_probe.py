#!/usr/bin/env python3
"""First-contact inference run for a llama.cpp model on Windows.

Starts llama-server on loopback, samples memory, paging, disk and GPU once a
second, runs the Q4D-03 behaviour checks and TTFT/throughput measurements, then
stops the server it started. Every number goes to a new timestamped directory.

    python scripts/q4d_probe.py <name> [--ctx N] [--model PATH] [-- server flags]

"Cold" is the first request after the server starts. The OS file cache is not
flushed (that needs administrator rights), so cold is not a cold-boot figure.
"""
import argparse
import ctypes
import json
import subprocess
import sys
import threading
import time
import urllib.request
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab.resource_guard import Guard, Limits  # noqa: E402
SERVER = r"D:\LLM-Tools\llama.cpp-bin\b13171-cuda13.5\llama-server.exe"
MODEL = (r"D:\LLM-Models\gguf\Qwen4-35B-A3B@3260a77d\UD-Q4_K_XL"
         r"\Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf")
ENGRAM = ["--load-mode", "mmap", "--lazy-mode", "on",
          "-ot", "per_layer_token_embd=CPU"]
PORT = 8091
COUNTERS = {
    "committed_bytes": r"\Memory\Committed Bytes",
    "commit_limit_bytes": r"\Memory\Commit Limit",
    "available_bytes": r"\Memory\Available Bytes",
    "pages_input_per_s": r"\Memory\Pages Input/sec",
    "pages_output_per_s": r"\Memory\Pages Output/sec",
    "pagefile_used_pct": r"\Paging File(_Total)\% Usage",
    "disk_read_bytes_per_s": r"\PhysicalDisk(_Total)\Disk Read Bytes/sec",
}


class _Value(ctypes.Structure):
    _fields_ = [("status", wintypes.DWORD), ("value", ctypes.c_double)]


class Pdh:
    """Windows performance counters by their English names, on any UI language."""

    def __init__(self):
        self.dll = ctypes.WinDLL("pdh")
        self.query = wintypes.HANDLE()
        self.dll.PdhOpenQueryW(None, None, ctypes.byref(self.query))
        self.handles = {}
        for key, path in COUNTERS.items():
            handle = wintypes.HANDLE()
            if self.dll.PdhAddEnglishCounterW(self.query, path, None,
                                              ctypes.byref(handle)) == 0:
                self.handles[key] = handle
        self.dll.PdhCollectQueryData(self.query)

    def read(self):
        self.dll.PdhCollectQueryData(self.query)
        out = {}
        for key, handle in self.handles.items():
            value = _Value()
            if self.dll.PdhGetFormattedCounterValue(
                    handle, 0x200, None, ctypes.byref(value)) == 0:
                out[key] = round(value.value, 1)
        return out


def gpu():
    """GPU figures, or {} when nvidia-smi fails (the guard treats that as lost monitoring)."""
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,utilization.gpu,temperature.gpu",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True,
                           timeout=10)
        mem, util, temp = (int(float(x)) for x in r.stdout.split(",")[:3])
        return {"vram_mib": mem, "gpu_util": util, "gpu_c": temp}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def trim_working_set(pid):
    """Ask Windows to move the server's clean mapped pages to the standby list.

    Weights uploaded to the GPU stay mapped in the process, so Available RAM
    falls by the size of the upload although the pages are clean file cache and
    cost nothing to drop. Only used while loading (--trim-load); the effect on
    RAM is recorded in the samples, and the same flag is used for every quant.
    """
    k32, psapi = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("psapi")
    k32.OpenProcess.restype = wintypes.HANDLE
    handle = k32.OpenProcess(0x0400 | 0x0100, False, pid)  # QUERY_INFORMATION | SET_QUOTA
    if not handle:
        return False
    try:
        return bool(psapi.EmptyWorkingSet(handle))
    finally:
        k32.CloseHandle(handle)


def kill_tree(pid):
    """Stop the server this run started, and its children, by pid only."""
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)


def pid_alive(pid):
    r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                       capture_output=True, text=True)
    return f'"{pid}"' in r.stdout


def port_in_use():
    import socket
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", PORT)) == 0


def llama_servers():
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq llama-server.exe", "/FO", "CSV", "/NH"],
                       capture_output=True, text=True)
    return [line for line in r.stdout.splitlines() if "llama-server" in line]


class Sampler(threading.Thread):
    def __init__(self, path, server, guard):
        super().__init__(daemon=True)
        self.pdh, self.path, self.server, self.guard = Pdh(), path, server, guard
        self.samples, self.phase, self.done = [], "load", False
        self.abort = None

    def trip(self, reason):
        """Stop the run: record why first, then kill the server this run started."""
        if self.abort is None:
            self.abort = reason
            self.phase = "aborted"
            print(f"GUARD ABORT: {reason}", flush=True)
        kill_tree(self.server.pid)

    def run(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            while not self.done:
                try:
                    row = {"t": round(time.time(), 2), "phase": self.phase,
                           **self.pdh.read(), **gpu()}
                    reason = self.guard.evaluate(row, row["t"])
                except Exception as exc:  # noqa: BLE001 - a broken monitor must stop the run
                    row, reason = {"t": round(time.time(), 2), "phase": self.phase}, \
                        f"monitor raised {exc!r}"
                self.samples.append(row)
                fh.write(json.dumps(row) + "\n")
                fh.flush()
                if reason:
                    self.trip(reason)
                time.sleep(1)

    def summary(self):
        phases = {}
        for row in self.samples:
            phases.setdefault(row["phase"], []).append(row)
        out = {}
        for phase, rows in phases.items():
            keys = [k for k in rows[0] if k not in ("t", "phase")]
            out[phase] = {"seconds": round(rows[-1]["t"] - rows[0]["t"], 1)}
            for k in keys:
                values = [r.get(k, 0) for r in rows]
                pick = min if k == "available_bytes" else max
                out[phase][k] = pick(values)
                if k.endswith("_per_s"):
                    out[phase][k + "_mean"] = round(sum(values) / len(values), 1)
        return out


def post(payload, stream=False):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/chat/completions",
                                 data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=600)


def timed(prompt, max_tokens):
    """Streamed request: time to first token plus the server's own timings."""
    payload = {"messages": [{"role": "user", "content": prompt}], "stream": True,
               "max_tokens": max_tokens, "temperature": 0, "cache_prompt": False,
               "chat_template_kwargs": {"enable_thinking": False},
               "timings_per_token": True}
    start, first, text, timings = time.perf_counter(), None, "", {}
    with post(payload) as resp:
        for raw in resp:
            line = raw.decode("utf-8").strip()
            if not line.startswith("data: ") or line.endswith("[DONE]"):
                continue
            chunk = json.loads(line[6:])
            delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
            piece = delta.get("content") or delta.get("reasoning_content")
            if piece:
                first = first or time.perf_counter()
                text += piece
            timings = chunk.get("timings") or timings
    return {"ttft_s": round(first - start, 3) if first else None,
            "wall_s": round(time.perf_counter() - start, 3),
            "timings": timings, "text": text[:600]}


def ask(content, **extra):
    payload = {"messages": [{"role": "user", "content": content}], "temperature": 0,
               "max_tokens": 400, "chat_template_kwargs": {"enable_thinking": False}}
    payload.update(extra)
    with post(payload) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    return body["choices"][0]


def behaviour():
    results = {}
    zh = ask("請用繁體中文兩句話說明什麼是記憶體分頁。")["message"]["content"]
    simplified = [c for c in "内页这时间说话为会应对发" if c in zh]
    results["traditional_chinese"] = {"pass": bool(zh) and not simplified,
                                      "simplified_chars": simplified, "text": zh}
    raw = ask('Return a JSON object with keys "city" (Taipei) and "population" (a number).',
              response_format={"type": "json_object"})["message"]["content"]
    try:
        obj = json.loads(raw)
        ok = obj.get("city") == "Taipei" and isinstance(obj.get("population"), (int, float))
    except ValueError:
        ok = False
    results["json"] = {"pass": ok, "text": raw}
    tool = {"type": "function", "function": {
        "name": "read_file", "description": "Read a text file",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                       "required": ["path"]}}}
    choice = ask("Open the file src/main.py and show me what is in it.", tools=[tool])
    calls = choice["message"].get("tool_calls") or []
    try:
        ok = (calls[0]["function"]["name"] == "read_file" and
              json.loads(calls[0]["function"]["arguments"])["path"] == "src/main.py")
    except (IndexError, KeyError, ValueError):
        ok = False
    results["tool_call"] = {"pass": ok, "finish": choice.get("finish_reason"), "calls": calls}
    return results


def quality():
    """Run the fixed set; keep every raw answer in result.json (local only)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import q4d_quality_set as qs
    rows, by_cat = [], {}
    for cat, prompt, check in qs.TASKS:
        text = ask(prompt, max_tokens=300)["message"]["content"] or ""
        ok = bool(check(text))
        rows.append({"category": cat, "prompt": prompt, "pass": ok, "answer": text[:400]})
        by_cat.setdefault(cat, []).append(ok)
    for prompt, name, key, value in qs.TOOL_TASKS:
        choice = ask(prompt, tools=qs.TOOLS)
        ok = qs.grade_tool(choice, name, key, value)
        rows.append({"category": "tool_call", "prompt": prompt, "pass": ok,
                     "answer": json.dumps(choice["message"].get("tool_calls"))[:300]})
        by_cat.setdefault("tool_call", []).append(ok)
    return {"items": rows, "by_category": {c: f"{sum(v)}/{len(v)}" for c, v in by_cat.items()},
            "total": f"{sum(r['pass'] for r in rows)}/{len(rows)}"}


def main():
    argv = sys.argv[1:]
    extra = argv[argv.index("--") + 1:] if "--" in argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--ctx", type=int, default=8192)
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--trim-load", action="store_true",
                    help="trim the server's working set once a second until it is healthy")
    ap.add_argument("--fill", type=int, default=0, metavar="TOKENS",
                    help="after the quick requests, send a prompt of about this many tokens "
                         "with a needle in the middle and check it is retrieved")
    ap.add_argument("--quality", action="store_true",
                    help="also run the fixed quality set (scripts/q4d_quality_set.py)")
    ap.add_argument("--quick", action="store_true",
                    help="two short requests only: no long prompt, no behaviour checks")
    ap.add_argument("--limit", action="append", default=[], metavar="KEY=VALUE",
                    help="override a lab.resource_guard.Limits field (used to test the guard)")
    args = ap.parse_args(argv[:argv.index("--")] if "--" in argv else argv)

    out = ROOT / "reports" / f"q4d-infer-{time.strftime('%Y%m%d-%H%M%S')}-{args.name}"
    out.mkdir(parents=True)
    command = [SERVER, "-m", args.model, "--host", "127.0.0.1", "--port", str(PORT),
               "-c", str(args.ctx), "--jinja", "--parallel", "1", *ENGRAM, *extra]
    result = {"command": command, "ctx": args.ctx, "verdict": "FAIL",
              "model_sha256": Path(args.model + ".verified").read_text().strip(),
              "git": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                                    capture_output=True, text=True).stdout.strip()}
    log = open(out / "server.log", "w", encoding="utf-8")
    limits = Limits()
    for item in args.limit:
        key, value = item.split("=", 1)
        setattr(limits, key, type(getattr(limits, key))(value))
    guard = Guard(limits)
    result["limits"] = limits.as_dict()
    result["trim_load"] = args.trim_load
    baseline = {**Pdh().read(), **gpu()}
    result["baseline"] = baseline
    refusal = guard.preflight(baseline)
    if not refusal and llama_servers():
        refusal = f"another llama-server is already running: {llama_servers()}"
    if not refusal and port_in_use():
        refusal = f"port {PORT} is already in use"
    if refusal:
        result.update(verdict="BLOCKED", error="preflight refused: " + refusal)
        (out / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False),
                                         encoding="utf-8")
        log.close()
        print(f"VERDICT=BLOCKED {refusal} evidence={out.name}")
        return
    server = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
    result["server_pid"] = server.pid
    sampler = Sampler(out / "samples.jsonl", server, guard)
    sampler.start()

    def watchdog():
        while not sampler.done:
            stale = guard.stale(time.time())
            if stale:
                sampler.trip(stale)
            time.sleep(2)

    threading.Thread(target=watchdog, daemon=True).start()
    start = time.time()
    try:
        while True:
            if sampler.abort:
                raise RuntimeError(f"guard abort: {sampler.abort}")
            if args.trim_load:
                trim_working_set(server.pid)
            if server.poll() is not None:
                raise RuntimeError(f"llama-server exited {server.returncode} during load")
            if time.time() - start > 900:
                raise RuntimeError("not healthy after 900s")
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=5)
                break
            except OSError:
                time.sleep(0.5 if args.trim_load else 2)
        result["load_s"] = round(time.time() - start, 1)
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/props", timeout=10) as r:
            result["build_info"] = json.loads(r.read()).get("build_info")
        long_prompt = "以下是一份編號清單。\n" + "\n".join(
            f"{i}. 第 {i} 項的狀態是待處理。" for i in range(300)) + "\n請只回答總共有幾項。"
        plan = (("cold", "Explain what a mixture-of-experts model is.", 64),
                ("warm", "Explain what a mixture-of-experts model is.", 64)) if args.quick else (
                ("cold", "Explain what a mixture-of-experts model is.", 200),
                ("warm", "Explain what a mixture-of-experts model is.", 200),
                ("warm_new", "Describe how a hash table resolves collisions.", 200),
                ("long_prompt", long_prompt, 32))
        for label, prompt, n in plan:
            sampler.phase = label
            result[label] = timed(prompt, n)
            print(label, result[label]["ttft_s"], result[label]["timings"], flush=True)
        if args.fill:
            sampler.phase = "fill"
            lines = max(10, int(args.fill / 17.4))
            body = [f"{i}. 第 {i} 項的狀態是待處理。" for i in range(lines)]
            body[lines // 2] = f"{lines // 2}. 這一項的通關密碼是 7319。"
            prompt = ("以下是一份編號清單。\n" + "\n".join(body)
                      + "\n請只回答清單中提到的通關密碼。")
            r = timed(prompt, 16)
            r["needle_found"] = "7319" in r["text"]
            result["fill"] = r
            print("fill", args.fill, r["ttft_s"], r["timings"].get("prompt_n"),
                  r["needle_found"], flush=True)
        if args.quality:
            sampler.phase = "quality"
            result["quality"] = quality()
        if args.quick:
            result["verdict"] = "PARTIAL"  # speed/memory only; behaviour not checked
        else:
            sampler.phase = "behaviour"
            result["behaviour"] = behaviour()
            passed = all(v["pass"] for v in result["behaviour"].values())
            result["verdict"] = "PASS" if passed else "PARTIAL"
    except Exception as exc:  # noqa: BLE001 - the failure is the evidence
        result["error"] = repr(exc)
    finally:
        sampler.done = True
        sampler.join(10)
        kill_tree(server.pid)
        try:
            server.wait(60)
        except subprocess.TimeoutExpired:
            pass
        log.close()
        time.sleep(1)
        result["cleanup"] = {"server_pid_alive": pid_alive(server.pid),
                             "port_in_use": port_in_use(),
                             "llama_servers_left": llama_servers()}
    if sampler.abort:
        result["verdict"], result["guard_abort"] = "ABORTED", sampler.abort
    result["resources"] = sampler.summary()
    (out / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False),
                                     encoding="utf-8")
    print(f"VERDICT={result['verdict']} load_s={result.get('load_s')} "
          f"error={result.get('error')} evidence={out.name}")
    for name, check in result.get("behaviour", {}).items():
        print(f"  {name}: {'PASS' if check['pass'] else 'FAIL'}")
    return 0 if result["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
