---
name: obsf-paper-plugin-deploy
description: Deploy a plugin JAR to the local Paper test server at D:\SF5-TestServer and decide whether it actually loaded. Use when building, copying or validating a Bukkit/Paper/Slimefun plugin, and whenever a claim depends on the difference between a JAR existing and a server having loaded it.
---

# Paper plugin deployment and runtime acceptance

## The server

| Thing | Value |
| --- | --- |
| Server root | `D:\SF5-TestServer` |
| **Plugin directory (the only deploy target)** | `D:\SF5-TestServer\plugins` |
| Launcher | `D:\SF5-TestServer\start.bat` |
| Paper build | `26.1.2-74-e4e17fc (MC: 26.1.2)` per `version_history.json` |
| Live log | `D:\SF5-TestServer\logs\latest.log` |
| Per-plugin config | `D:\SF5-TestServer\plugins\<PluginName>\` |

A JAR is loaded **only** from `D:\SF5-TestServer\plugins`, non-recursively.

Wrong targets that look plausible and silently do nothing:

- `D:\SF5-TestServer\` — the server root. A JAR here is never loaded. This has
  already happened in this project: `Slimefun-5.3.3.jar` currently sits in the
  server root while `plugins\` holds `Slimefun-5.0.0-UNOFFICIAL.jar`. The newer
  JAR is not in use, and nothing in the server output says so.
- `D:\SF5-TestServer\versions\` — Paper's own jar cache.
- `D:\SF5-TestServer\libraries\` — resolved Maven dependencies.
- `D:\SF5-TestServer\plugins\<PluginName>\` — that is the plugin's *data*
  directory, not a load path.
- `plugins\update\` — only applied by some forks, at restart. Do not rely on it.

## Before deploying, check the JAR is loadable

```powershell
. 'D:\OB-SF-Subclass\開發資料\local-agent-env-v2\lib\Preamble.ps1'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::OpenRead($jar)
try { $zip.Entries.FullName } finally { $zip.Dispose() }
```

`plugin.yml` must exist at the archive root and declare `name`, `main` and
`api-version`. A `main` class that is not in the archive, or an `api-version`
above the server's, makes the server reject the plugin at enable time with the
JAR sitting correctly in `plugins\`. Check `depend:` too — a declared dependency
that is absent prevents enabling.

## Deployment

Deployment is a stop, copy, start — never a hot copy over a running server.

```powershell
# 1. Stop the server through its console. Do not kill the process.
# 2. Copy, with the version in the filename, and remove the older copy
#    explicitly rather than letting two versions of one plugin coexist.
Copy-Item -LiteralPath $jar -Destination 'D:\SF5-TestServer\plugins\' -Confirm:$false
# 3. Start the server via start.bat, through cmd.exe (see obsf-pwsh-exec).
```

Two JARs declaring the same `plugin.yml` `name` in `plugins\` is an
unpredictable state. Resolve it before starting.

## Artifact validation is not runtime acceptance

Keep these two verdicts separate and never let the first imply the second.

**Artifact validation** — what you can check with the server stopped:

- the file exists at the expected path, with this run's timestamp;
- its SHA-256 matches the build output;
- the archive opens and contains `plugin.yml` and the declared `main` class;
- `plugin.yml` fields parse and the `api-version` is not above the server's.

Passing all of that means *the artifact is well-formed and correctly placed*. It
says nothing about behaviour.

**Runtime acceptance** — only from a server that actually ran this JAR:

- `logs\latest.log` from **this** start shows the plugin enabling, with the
  version string you expect;
- no `ClassNotFoundException`, `UnknownDependencyException`, `Invalid plugin.yml`
  or "Could not load" entry naming it;
- the plugin's own expected effect is observed — its command responds, its
  registrations appear, or its output file was written by this run;
- the server reached "Done (…)! For help, type help".

Required phrasing in reports:

- "Artifact validated" — hashes and structure checked, server not run.
- "Runtime accepted" — the log evidence above, from a fresh start, is attached.

Never write "deployed and working", "verified in game", or "the plugin loads"
from a successful copy. A copy is a copy.

If the server must not be restarted — which is the default assumption unless the
user says otherwise — then say exactly this: artifact validated, runtime
acceptance not performed, and name what evidence a later restart would need to
produce. Print the deployment commands instead of running them.
