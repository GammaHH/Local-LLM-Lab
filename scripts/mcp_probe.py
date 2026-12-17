"""Minimal MCP stdio client: prove an external process can call a bridge tool.

This settles the question the relay design depends on. Agent Bridge's
`usage_limits` is exposed only as an MCP tool -- the bridge CLI has no usage,
limits or quota subcommand -- so a standalone orchestrator must either speak
MCP to the published server or give up and run a whole agent session.

The plugin declares its server as a plain stdio process, so this spawns exactly
that published command and speaks JSON-RPC 2.0 over newline-delimited stdio.
Nothing is patched; the shipped server is invoked as shipped.

Standard library only, per CLAUDE.md.
"""
import json
import os
import subprocess
import sys
import threading
import time


def reader(pipe, out, done):
    for line in pipe:
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except ValueError:
            # Servers may emit non-JSON logging on stdout; keep it for context
            # rather than discarding evidence.
            out.append({"_raw": line[:300]})
    done.set()


def main():
    env = dict(os.environ)

    # Any stdio MCP server can be probed, not only the bridge. MCP_COMMAND is a
    # JSON array giving the exact published command; it exists so the same
    # client can check the session-handoff server's tool surface without
    # spending a model turn on it.
    explicit = os.environ.get("MCP_COMMAND")
    if explicit:
        try:
            argv = json.loads(explicit)
        except ValueError:
            print("BLOCKED: MCP_COMMAND - not valid JSON")
            return 2
        if not argv or not isinstance(argv, list):
            print("BLOCKED: MCP_COMMAND - must be a non-empty JSON array")
            return 2
    else:
        root = os.environ.get("BRIDGE_PLUGIN_ROOT")
        if not root:
            print("set BRIDGE_PLUGIN_ROOT, or MCP_COMMAND for another server")
            return 2
        server = os.path.join(root, "dist", "server.mjs")
        if not os.path.isfile(server):
            print(f"BLOCKED: {server} - not found")
            return 1
        node = os.environ.get("NODE_BIN", "node")
        agent = os.environ.get("BRIDGE_AGENT", "claude")
        env["CLAUDE_PLUGIN_ROOT"] = root
        argv = [node, server, f"--agent={agent}"]
    print(f"spawning: {' '.join(argv)}")
    p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, env=env,
                         encoding="utf-8", errors="replace", bufsize=1)

    received, done = [], threading.Event()
    threading.Thread(target=reader, args=(p.stdout, received, done), daemon=True).start()
    errs = []
    threading.Thread(target=lambda: [errs.append(l.rstrip()) for l in p.stderr],
                     daemon=True).start()

    def send(obj):
        p.stdin.write(json.dumps(obj) + "\n")
        p.stdin.flush()

    def wait_for(request_id, timeout=90):
        deadline = time.time() + timeout
        while time.time() < deadline:
            for m in list(received):
                if isinstance(m, dict) and m.get("id") == request_id:
                    return m
            if p.poll() is not None:
                return None
            time.sleep(0.2)
        return None

    send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
          "params": {"protocolVersion": "2025-06-18",
                     "capabilities": {},
                     "clientInfo": {"name": "llmlab-external-probe",
                                    "version": "1.0.0"}}})
    init = wait_for(1)
    if init is None:
        print("BLOCKED: initialize - no response")
        print("stderr:", "\n".join(errs[-10:]) or "(none)")
        p.kill()
        return 1
    srv = (init.get("result") or {}).get("serverInfo") or {}
    print(f"initialize OK: server={srv.get('name')} version={srv.get('version')}")

    send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})

    send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    listed = wait_for(2)
    names = []
    if listed and listed.get("result"):
        names = [t.get("name") for t in listed["result"].get("tools", [])]
        print(f"tools/list OK: {len(names)} tools")

    want = os.environ.get("MCP_TOOL", "usage_limits")
    if os.environ.get("MCP_LIST_ONLY"):
        want_schema = set(filter(None, os.environ.get("MCP_SCHEMAS", "").split(",")))
        tools = {t.get("name"): t for t in (listed["result"].get("tools", []))}
        for n in sorted(names):
            print("  tool:", n)
            if n in want_schema:
                t = tools.get(n) or {}
                first = ((t.get("description") or "").splitlines() or [""])[0]
                print("    desc:", first[:160])
                schema = t.get("inputSchema") or {}
                props = schema.get("properties") or {}
                req = set(schema.get("required") or [])
                for key in sorted(props):
                    mark = "*" if key in req else " "
                    typ = props[key].get("type", "?")
                    desc = (((props[key].get("description")) or "").splitlines() or [""])[0][:80]
                    print(f"    {mark} {key} ({typ}): {desc}")
        p.terminate()
        print("VERDICT=PASS")
        return 0

    try:
        args = json.loads(os.environ.get("MCP_TOOL_ARGS", "{}"))
    except ValueError:
        print("BLOCKED: MCP_TOOL_ARGS - not valid JSON")
        return 2

    verdict = "FAIL"
    if want in names:
        send({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
              "params": {"name": want, "arguments": args}})
        called = wait_for(3, timeout=120)
        if called is None:
            print("BLOCKED: tools/call usage_limits - no response")
        elif called.get("error"):
            print("tools/call returned an error:", json.dumps(called["error"])[:500])
        else:
            content = (called.get("result") or {}).get("content") or []
            text = "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
            print(f"=== {want}, read from OUTSIDE an agent session ===")
            print(text.strip()[:int(os.environ.get("MCP_MAX_CHARS", "1200"))] or "(empty)")
            verdict = "PASS" if text.strip() else "EMPTY"
    else:
        print(f"{want} not offered by this server instance")

    try:
        p.stdin.close()
    except Exception:
        pass
    p.terminate()
    try:
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()

    if errs:
        print("\n--- server stderr (last 6) ---")
        for l in errs[-6:]:
            print("  " + l[:200])
    print("VERDICT=" + verdict)
    return 0 if verdict == "PASS" else 1


sys.exit(main())
