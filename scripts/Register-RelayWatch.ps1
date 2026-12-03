<#
Register the autonomous relay watcher with Windows Task Scheduler.

Why Task Scheduler: it runs when no agent session exists, which is the whole
requirement -- a watcher living inside an agent dies with the quota that killed
the agent. Reused rather than built: no service, no daemon, no new dependency.

Scope, deliberately narrow:
  * A USER task. No elevation, no SYSTEM account, no stored password.
  * It only runs scripts/relay_watch.py, which refuses to act unless every
    guard passes and can only ever resume work this project registered.
  * Interval chosen to match the shortest quota window, not to poll hard.

ROLLBACK: Unregister-ScheduledTask -TaskName 'LocalLLMLab-RelayWatch' -Confirm:$false
#>
[CmdletBinding()]
param(
    [string]$TaskName = 'LocalLLMLab-RelayWatch',
    [int]$IntervalMinutes = 20,
    [switch]$WhatIfOnly
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$watcher = Join-Path $repo 'scripts\relay_watch.py'
if (-not (Test-Path -LiteralPath $watcher)) { throw "BLOCKED: $watcher - not found" }

$python = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $python) { throw 'BLOCKED: python - not on PATH' }

$bridge = 'C:\Users\Owner\.claude\plugins\cache\agent-bridge\agent-bridge\0.33.1'
if (-not (Test-Path -LiteralPath $bridge)) {
    Write-Warning "bridge plugin root not found at $bridge; the watcher will report BLOCKED until it is corrected"
}

# A wrapper is needed because a scheduled task cannot set environment
# variables, and the watcher needs BRIDGE_PLUGIN_ROOT to find the quota server.
$wrapper = Join-Path $repo 'scripts\relay_watch_run.cmd'
@"
@echo off
rem Launched by Windows Task Scheduler. Sets only what the watcher needs.
set BRIDGE_PLUGIN_ROOT=$bridge
set NODE_BIN=C:\Program Files\nodejs\node.exe
set WSL_DISTRO=Ubuntu-24.04
cd /d "$repo"
"$python" -I "$watcher" >> "$repo\reports\relay-watch-run.log" 2>&1
"@ | Set-Content -LiteralPath $wrapper -Encoding ASCII
Write-Output "wrapper written: $wrapper"

if ($WhatIfOnly) {
    Write-Output '--- would register ---'
    Write-Output "  task:     $TaskName"
    Write-Output "  action:   $wrapper"
    Write-Output "  trigger:  every $IntervalMinutes minutes, indefinitely"
    Write-Output "  runlevel: Limited (no elevation)"
    Write-Output "  rollback: Unregister-ScheduledTask -TaskName '$TaskName' -Confirm:`$false"
    return
}

$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($existing) {
    Write-Output "already registered; updating in place rather than creating a duplicate"
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}

$action  = New-ScheduledTaskAction -Execute $wrapper
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) `
            -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries `
            -DontStopIfGoingOnBatteries -StartWhenAvailable `
            -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 15)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" `
            -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal `
    -Description 'Local-LLM-Lab: resume unfinished work after a quota reset. Reads quota via Agent Bridge; refuses unless every guard passes.' | Out-Null

$t = Get-ScheduledTask -TaskName $TaskName
Write-Output "registered: $($t.TaskName) state=$($t.State)"
Write-Output "  MultipleInstances=IgnoreNew prevents overlapping runs"
Write-Output "  rollback: Unregister-ScheduledTask -TaskName '$TaskName' -Confirm:`$false"
