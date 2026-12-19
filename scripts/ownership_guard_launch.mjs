// Portable launcher for the UserPromptSubmit ownership guard.
//
// The gate itself is Python, but no Python command name works on both hosts:
// Windows has a working `python` while `python3` is the Microsoft Store stub
// that prints an advert and fails, and WSL Ubuntu has only `python3`. The one
// interpreter guaranteed wherever Claude Code runs is node, because Claude Code
// needs it -- so node resolves Python rather than the settings file guessing.
//
// Fails open, always. It prints `{}` and exits 0 on any problem: a gate that
// cannot run must get out of the way, never wedge a session.
import { spawn, spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const gate = join(here, "ownership_guard.py");

const allow = (why) => {
  if (why) process.stderr.write(`stop gate launcher: ${why}\n`);
  process.stdout.write("{}\n");
  process.exit(0);
};

if (!existsSync(gate)) allow(`${gate} not found`);

// Probe candidates by actually running one, because a name existing on PATH
// does not mean it is a working interpreter -- the Store stub is exactly that.
const candidates = process.platform === "win32"
  ? ["python", "py", "python3"]
  : ["python3", "python"];

let interpreter = null;
for (const c of candidates) {
  try {
    const r = spawnSync(c, ["-c", "import sys; print(sys.version_info[0])"],
                        { encoding: "utf8", timeout: 20000 });
    if (r.status === 0 && (r.stdout || "").trim() === "3") { interpreter = c; break; }
  } catch { /* try the next one */ }
}
if (!interpreter) allow("no working python3 interpreter found");

// Forward the hook payload through unchanged.
let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (d) => { input += d; });
process.stdin.on("end", () => {
  const child = spawn(interpreter, ["-X", "utf8", gate], {
    cwd: join(here, ".."),
    stdio: ["pipe", "pipe", "inherit"],
    env: { ...process.env, PYTHONIOENCODING: "utf-8" },
  });
  let out = "";
  child.stdout.setEncoding("utf8");
  child.stdout.on("data", (d) => { out += d; });
  child.on("error", () => allow("could not start the gate"));
  child.on("close", () => {
    const text = out.trim();
    if (!text) return allow("gate produced no output");
    try { JSON.parse(text); } catch { return allow("gate output was not JSON"); }
    process.stdout.write(text + "\n");
    process.exit(0);
  });
  child.stdin.end(input || "{}");
});
