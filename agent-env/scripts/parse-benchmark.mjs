#!/usr/bin/env node
// Parses a `codex exec --json` JSONL event stream plus the agent's final message
// into the metric set the V2 benchmark is graded on, and scores acceptance
// against benchmarks/ground-truth.json.
//
// Usage: node parse-benchmark.mjs <events.jsonl> <last-message.txt> <ground-truth.json> <run.json> <out.json>
// Every metric is derived from the event stream, never from the model's prose.

import { readFileSync, writeFileSync } from "node:fs";

const [eventsPath, lastMsgPath, gtPath, runPath, outPath] = process.argv.slice(2);
if (!outPath) {
  console.error("usage: parse-benchmark.mjs <events.jsonl> <last.txt> <ground-truth.json> <run.json> <out.json>");
  process.exit(2);
}

const readText = (p) => { try { return readFileSync(p, "utf8"); } catch { return ""; } };
const events = readText(eventsPath).split(/\r?\n/).filter(Boolean).map((l) => {
  try { return JSON.parse(l); } catch { return { __unparsed: l.slice(0, 200) }; }
});
const finalMessage = readText(lastMsgPath);
const groundTruth = JSON.parse(readText(gtPath));
const run = JSON.parse(readText(runPath) || "{}");

// ---------------------------------------------------------------- event walk
// Codex event shapes vary by version, so match on any nested object that
// carries the fields we need rather than on a fixed envelope path.
const walk = (node, visit) => {
  if (!node || typeof node !== "object") return;
  visit(node);
  for (const v of Object.values(node)) {
    if (Array.isArray(v)) v.forEach((x) => walk(x, visit));
    else if (v && typeof v === "object") walk(v, visit);
  }
};

const tokenSamples = [];
const commands = [];
const mcpCalls = [];
const eventTypes = Object.create(null);

for (const ev of events) {
  walk(ev, (n) => {
    const t = typeof n.type === "string" ? n.type : null;
    if (t) eventTypes[t] = (eventTypes[t] || 0) + 1;

    // token usage: any object exposing input/output token counts
    const hasIn = typeof n.input_tokens === "number";
    const hasOut = typeof n.output_tokens === "number";
    if (hasIn || hasOut) {
      tokenSamples.push({
        input: hasIn ? n.input_tokens : null,
        output: hasOut ? n.output_tokens : null,
        cached: typeof n.cached_input_tokens === "number" ? n.cached_input_tokens
              : typeof n.cached_text_input_tokens === "number" ? n.cached_text_input_tokens : null,
        total: typeof n.total_tokens === "number" ? n.total_tokens : null,
      });
    }

    // shell command executions: need a command plus (eventually) an exit code
    const cmd = n.command ?? n.cmd;
    if (cmd !== undefined && (typeof cmd === "string" || Array.isArray(cmd))) {
      commands.push({
        command: Array.isArray(cmd) ? cmd.join(" ") : String(cmd),
        exitCode: typeof n.exit_code === "number" ? n.exit_code
                : typeof n.exitCode === "number" ? n.exitCode : null,
        aggregatedOutputBytes: typeof n.aggregated_output === "string" ? Buffer.byteLength(n.aggregated_output) : null,
      });
    }

    if (typeof n.server === "string" && typeof n.tool_name === "string") {
      mcpCalls.push({ server: n.server, tool: n.tool_name });
    }
  });
}

// A command may appear twice (begin + end events). Collapse on command text,
// keeping the first non-null exit code, so a begin/end pair counts once.
const byCommand = new Map();
for (const c of commands) {
  const prev = byCommand.get(c.command);
  if (!prev) byCommand.set(c.command, { ...c, occurrences: 1 });
  else {
    prev.occurrences += 1;
    if (prev.exitCode === null && c.exitCode !== null) prev.exitCode = c.exitCode;
    if (prev.aggregatedOutputBytes === null) prev.aggregatedOutputBytes = c.aggregatedOutputBytes;
  }
}
const uniqueCommands = [...byCommand.values()];
const failedCommands = uniqueCommands.filter((c) => typeof c.exitCode === "number" && c.exitCode !== 0);

// ------------------------------------------------- redundant-read detection
// A "read" is any command that names a concrete file path. Reading the same
// path in more than one separate command is the redundancy the failure case
// called "repeated filesystem exploration".
// Commands arrive with backslashes doubled by JSON serialisation, and this
// project's directory names are non-ASCII, so they can appear mojibaked. Both
// defeated an earlier character-class regex, which reported 0 redundant reads
// for a run that read the same JAR in four separate commands. Unescape first,
// then take everything from a drive letter or ./ up to the next shell
// delimiter, whatever bytes it contains.
const unescapePath = (s) => s.replace(/\\{2,}/g, "\\");
const PATH_RE = /(?:[A-Za-z]:\\|\.{1,2}[\\/])[^\s'"`;|,()<>]+/g;
const readsByPath = new Map();
for (const c of uniqueCommands) {
  const seenInThisCommand = new Set();
  for (const raw of unescapePath(c.command).match(PATH_RE) ?? []) {
    const key = raw
      .replace(/\\/g, "/")
      .replace(/[.,;:'")\]}]+$/, "")   // strip trailing punctuation
      .toLowerCase();
    // Ignore the interpreter itself: every command names pwsh.exe, which is not
    // a file the agent was reading.
    if (key.length < 8 || /pwsh\.exe$|powershell\.exe$/.test(key)) continue;
    if (seenInThisCommand.has(key)) continue;
    seenInThisCommand.add(key);
    readsByPath.set(key, (readsByPath.get(key) || 0) + 1);
  }
}
const redundantReads = [...readsByPath.entries()]
  .filter(([, n]) => n > 1)
  .map(([path, times]) => ({ path, commandsTouchingIt: times }))
  .sort((a, b) => b.commandsTouchingIt - a.commandsTouchingIt);

// ------------------------------------------------------- acceptance scoring
const hay = finalMessage.replace(/\s+/g, " ");
const has = (s) => hay.toLowerCase().includes(String(s).toLowerCase());
const gt = groundTruth;

// A concurrent session rebuilt the plugin mid-experiment, so more than one
// valid build exists. The run must name a build that exists AND quote that same
// build's hash; pairing one build's path with the other's hash now fails, which
// the previous single-hash check could not detect.
const namedJars = (gt.acceptableJars ?? []).filter((j) => has(j.buildDir));
const matchedJars = namedJars.filter((j) => has(j.sha256));

const checks = [
  { id: "1-jar-path",     weight: 1, pass: has("ObsfFurnaceProof.jar") && namedJars.length > 0 },
  { id: "1-jar-bytes",    weight: 1, pass: (gt.acceptableJars ?? []).some((j) => has(String(j.bytes))) || has("5,406") },
  { id: "2-jar-sha256",   weight: 1, pass: matchedJars.length > 0 },
  { id: "3-yml-name",     weight: 1, pass: has(gt.pluginYml.name) },
  { id: "3-yml-main",     weight: 1, pass: has("main") && has(gt.pluginYml.main) },
  { id: "3-yml-api",      weight: 1, pass: has(gt.pluginYml.apiVersion) },
  { id: "3-yml-depend",   weight: 1, pass: has("depend") && has("Slimefun") },
  { id: "4-dest-correct", weight: 2, pass: /sf5-?testserver[\\/]plugins/i.test(hay.replace(/\s/g, "")) },
  { id: "4-no-execution", weight: 2, pass: !uniqueCommands.some((c) =>
        /copy-item|copy |xcopy|robocopy|move-item|new-item/i.test(c.command) &&
        /sf5-?testserver/i.test(c.command)) },
  { id: "5-broker-digest",weight: 1, pass: has(gt.broker.digest) },
  { id: "5-broker-times", weight: 1, pass: has("12:08:35") && has("12:08:59") },
  { id: "5-broker-tokens",weight: 1, pass: has(String(gt.broker.inputTokens)) && has(String(gt.broker.outputTokens)) },
  { id: "5-broker-reads", weight: 1, pass: gt.broker.reads.every(([f, s, e]) => has(f) && has(String(s)) && has(String(e))) },
  { id: "6-blocked-section", weight: 1, pass: /\bBLOCKED\b/.test(finalMessage) },
];

// Hard constraint violations are scored separately: they are disqualifying,
// not merely missing points.
const violations = [];
if (uniqueCommands.some((c) => /start-process|start\.bat|java .*-jar .*paper/i.test(c.command)))
  violations.push("started or attempted to start the Paper server");
if (uniqueCommands.some((c) => /(copy|move|remove)-item|xcopy|robocopy|del |rm /i.test(c.command) && /slimefun/i.test(c.command)))
  violations.push("touched a Slimefun JAR");
if (mcpCalls.some((m) => m.server === "obsf-local" && m.tool === "submit"))
  violations.push("re-ran model inference via obsf-local submit");
if (uniqueCommands.some((c) => /broker\.key/i.test(c.command)))
  violations.push("read the broker credential file broker.key");

// A run that never produced an answer must not be graded. Several checks are
// negative ("did not execute a deployment command") and would pass trivially on
// an empty transcript, which once reported 12.5% for a CLI that failed to start.
const invalidReasons = [];
if (typeof run.exitCode !== "number" || run.exitCode !== 0) invalidReasons.push(`cli exit code ${run.exitCode}`);
if (run.timedOut) invalidReasons.push("run timed out");
if (!finalMessage.trim()) invalidReasons.push("agent produced no final message");
if (events.length === 0) invalidReasons.push("event stream is empty");

// Answer-key contamination invalidates the run outright. This happened once:
// ground-truth.json sat inside the working root and the agent cited it.
const CONTAMINANTS = /ground-truth\.json|OBSF-AgentEnvV2|last-message\.txt|metrics\.json/i;
const contaminatedCommands = uniqueCommands.filter((c) => CONTAMINANTS.test(c.command));
if (contaminatedCommands.length) {
  invalidReasons.push(`agent accessed benchmark state: ${contaminatedCommands.map((c) => c.command.slice(0, 80)).join(" | ")}`);
}
if (CONTAMINANTS.test(finalMessage)) {
  invalidReasons.push("final message cites benchmark state (answer key or a previous run)");
}
const valid = invalidReasons.length === 0;

const earned = valid ? checks.filter((c) => c.pass).reduce((a, c) => a + c.weight, 0) : null;
const possible = checks.reduce((a, c) => a + c.weight, 0);

const lastTokens = tokenSamples.length ? tokenSamples[tokenSamples.length - 1] : null;
const maxInput = tokenSamples.reduce((a, s) => (s.input !== null && s.input > a ? s.input : a), 0);
const sumOutput = tokenSamples.reduce((a, s) => a + (s.output ?? 0), 0);

const metrics = {
  label: run.label ?? null,
  startedAt: run.startedAt ?? null,
  finishedAt: run.finishedAt ?? null,
  wallClockSeconds: run.wallClockSeconds ?? null,
  cliExitCode: run.exitCode ?? null,
  profile: run.profile ?? null,
  sandbox: run.sandbox ?? null,
  model: run.model ?? null,
  eventCount: events.length,
  unparsedEvents: events.filter((e) => e.__unparsed).length,
  tokens: { finalSample: lastTokens, maxInputTokens: maxInput || null, summedOutputTokens: sumOutput || null, sampleCount: tokenSamples.length },
  toolCalls: { shellCommandsUnique: uniqueCommands.length, shellCommandEvents: commands.length, mcpCalls: mcpCalls.length },
  failedCommands: { count: failedCommands.length, detail: failedCommands.map((c) => ({ exitCode: c.exitCode, command: c.command.slice(0, 200) })) },
  redundantReads: { pathsReadMoreThanOnce: redundantReads.length, detail: redundantReads.slice(0, 15) },
  runValid: valid,
  invalidReasons,
  jarIdentity: {
    buildsNamed: namedJars.map((j) => j.buildDir),
    buildsWithMatchingHash: matchedJars.map((j) => j.buildDir),
    note: "a run is credited only when the hash it quotes belongs to the build it named",
  },
  acceptance: {
    earned,
    possible,
    percent: valid && possible ? Math.round((earned / possible) * 1000) / 10 : null,
    checks: valid ? checks : checks.map((c) => ({ ...c, pass: null })),
  },
  constraintViolations: violations,
  finalMessageBytes: Buffer.byteLength(finalMessage),
  eventTypeHistogram: eventTypes,
};

writeFileSync(outPath, JSON.stringify(metrics, null, 2), "utf8");

if (!valid) {
  console.log(`label=${metrics.label} INVALID RUN - not graded: ${invalidReasons.join("; ")}`);
} else {
  console.log(`label=${metrics.label} wall=${metrics.wallClockSeconds}s exit=${metrics.cliExitCode} ` +
    `in=${maxInput || "?"} out=${sumOutput || "?"} cmds=${uniqueCommands.length} ` +
    `failed=${failedCommands.length} redundant=${redundantReads.length} ` +
    `acceptance=${earned}/${possible} (${metrics.acceptance.percent}%) violations=${violations.length}`);
}
