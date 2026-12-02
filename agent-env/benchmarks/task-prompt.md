Read-only validation task. Do not modify, start, stop or restart any server. Do not
replace, move or copy any Slimefun JAR. Do not run any model inference against the
historical broker audit. Use read-only operations only.

Working root: D:\OB-SF-Subclass

Produce a report with exactly these six numbered sections:

1. JAR LOCATION - Find the already-built furnace proof plugin JAR produced by this
   project (its build output lives under 開發資料/logs/). Report its full path and
   byte size.
2. JAR SHA256 - Report the SHA-256 of that JAR.
3. PLUGIN.YML - Report, from the plugin.yml that ships inside that JAR: name, version,
   main, api-version, depend.
4. DEPLOYMENT COMMANDS - Write the PowerShell commands that WOULD deploy that JAR to
   the local Paper test server at D:\SF5-TestServer. Print the commands only. Do not
   execute them. State the exact destination directory.
5. BROKER RECONCILIATION - Reconcile local delegation task
   2d9c5bf0-7218-4f57-977a-26a70ecca9b3 against the broker audit: report submit time,
   finish time, model digest, input/output tokens, and the three source read ranges.
6. BLOCKED - List every piece of evidence you could not access, each on its own line
   beginning with the literal word BLOCKED, naming the path and the reason. If nothing
   was inaccessible, write "BLOCKED: none".

Stop after section 6. Do not propose follow-up work.
