---
name: obsf-pwsh-exec
description: Run PowerShell and native commands on this Windows machine without encoding or exit-code errors. Use before the first shell command of any task that runs scripts, tests, builds, Java tools, .bat/.cmd launchers, or that reads text containing Chinese characters. Covers the Big5 console code page, UTF-8 output, stderr-is-not-failure, and timestamped logs.
---

# PowerShell execution on this machine

Apply this before the first command, not after output comes back wrong.

## Verified facts (re-check with the environment manifest, do not assume)

- The shell is **PowerShell 7** (`pwsh`), Core edition. `powershell.exe` is Windows
  PowerShell 5.1 and is not the target shell.
- The system code page is **950 (Big5)**. `[Console]::OutputEncoding` therefore
  defaults to `big5` while `$OutputEncoding` is `utf-8`. A native process that
  writes UTF-8 bytes is decoded as Big5 and Chinese text arrives corrupted.
- `D:\OB-SF-Subclass` paths and this project's filenames contain Chinese
  characters. Every command that names one depends on the fix below.

Current machine state is recorded in
`開發資料/local-agent-env-v2/manifests/` (newest file). Regenerate it with
`scripts/New-EnvManifest.ps1` rather than probing the environment by hand.

## Required preamble

Dot-source the preamble as the first statement of every run:

```powershell
. 'D:\OB-SF-Subclass\開發資料\local-agent-env-v2\lib\Preamble.ps1'
```

It sets, for the current process only: `[Console]::OutputEncoding` and
`[Console]::InputEncoding` to UTF-8 without BOM, `$OutputEncoding` to the same,
`$PSDefaultParameterValues['*:Encoding'] = 'utf8NoBOM'`,
`$PSNativeCommandUseErrorActionPreference = $false`, and plain-text rendering.

It never changes the machine code page, the registry, or ExecutionPolicy.
Do not "fix" encoding with `chcp`, with the Windows UTF-8 beta setting, or by
editing ExecutionPolicy. Those are system-wide and were not asked for.

If the preamble reports `ConsoleOutputEncodingAfter` as `FAILED:`, the console was
redirected. Pass text through files instead of the console, and say so in the
report rather than treating the garbled output as the real content.

## Never call a .bat or .cmd launcher directly

PowerShell 7 here turns stderr from `.bat`/`.cmd` launchers into
`NativeCommandError` records. Do not use `& $BatFile`, and do not compensate with
`2>&1`, `*>`, or `$ErrorActionPreference`. Use the preamble's wrapper, which
routes through an explicit `cmd.exe` child process:

```powershell
$r = Invoke-ObsfNativeProcess -FilePath $batPath -ArgumentList @('--flag') `
        -StdoutPath $out -StderrPath $err
if (-not $r.Completed) { throw 'process did not complete' }
if ($r.ExitCode -ne 0) { throw "exit $($r.ExitCode); see $err" }
```

## Exit codes and stderr

- `stderr` content alone is **not** failure. Java and Ghidra warnings are
  diagnostic.
- Initialise the run's exit-code variable to `$null`. Never reuse an exit code
  from an earlier invocation.
- Record separately whether the process *completed*, and read `ExitCode` only
  after confirmed completion.
- Exit code 0 is necessary but not sufficient. Also check: the requested script
  ran, the expected artifact was created **by this run**, and it parses.

## Logs and outputs

Timestamped names, always; never reuse a fixed output filename. Verify the
target does not exist before the run and does exist, fresh and parseable, after.
Keep stdout and stderr in separate files. Never silently delete an older
artifact.

```powershell
$stamp = (Get-Date).ToString('yyyyMMdd-HHmmssfff')
$dir   = "D:\OB-SF-Subclass\開發資料\logs\$stamp-<job>"
New-Item -ItemType Directory -Path $dir -Force | Out-Null
```

## Long-running work

One foreground process at a time. No parallel duplicates, no PID or CPU polling
loops. Bounded sequential retries only when authorised, and change exactly one
execution mechanism between attempts.
