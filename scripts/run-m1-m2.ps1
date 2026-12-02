# Runs M1 then M2 for each student, sequentially. Stops at the first failure.
# Usage (project root):  .\scripts\run-m1-m2.ps1 [-Students qwen,mimo] [-K 5]
param(
    [string[]]$Students = @("qwen", "mimo"),
    [int]$K = 5
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

function Invoke-Lab {
    param([string[]]$LabArgs)
    Write-Host ">> python -m lab $($LabArgs -join ' ')" -ForegroundColor Cyan
    & python -m lab @LabArgs
    if ($LASTEXITCODE -ne 0) { throw "python -m lab $($LabArgs -join ' ') failed (exit $LASTEXITCODE)" }
}

Invoke-Lab @("check-env")
Invoke-Lab @("validate-tasks")

foreach ($s in $Students) {
    Invoke-Lab @("m1", "--student", $s, "--k", "$K")
    $m1 = Get-ChildItem -Path runs -Directory | Where-Object { $_.Name -like "*-m1-$s" } |
          Sort-Object Name | Select-Object -Last 1
    if (-not $m1) { throw "no m1 run found for $s" }
    Invoke-Lab @("m2", "--student", $s, "--from-run", $m1.FullName)
}
Write-Host "Done. Reports: runs\*\report.md" -ForegroundColor Green
