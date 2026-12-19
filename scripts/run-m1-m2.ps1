# Runs M1 then M2 for each student, sequentially. Stops at the first failure.
# Usage (project root):  .\scripts\run-m1-m2.ps1 [-Students qwen,mimo] [-K 5]
param(
    [string[]]$Students = @("qwen", "mimo"),
    [int]$K = 5
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
$pythonExe = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
if ($pythonExe -match '\.(cmd|bat)$') { throw 'A Python executable is required' }

function Invoke-Lab {
    param([string[]]$LabArgs, [string]$ExpectedInvocation)
    Write-Host ">> python -m lab $($LabArgs -join ' ')" -ForegroundColor Cyan
    $lastLine = $null
    $exitCode = $null
    $completed = $false
    $global:LASTEXITCODE = $null
    & $pythonExe -m lab @LabArgs | ForEach-Object { $lastLine = $_; Write-Host $_ }
    $completed = $null -ne $LASTEXITCODE
    if ($completed) { $exitCode = $LASTEXITCODE }
    if (-not $completed -or $exitCode -ne 0) { throw "lab command failed (exit $exitCode)" }
    if ($LabArgs -contains '--print-run-path') {
        $receipt = $lastLine | ConvertFrom-Json -AsHashtable -ErrorAction Stop
        if ($receipt -isnot [System.Collections.IDictionary] -or
            $receipt.invocation_id -cne $ExpectedInvocation -or
            $receipt.completed_run -isnot [string] -or
            $receipt.run_id -isnot [string] -or
            -not [IO.Path]::IsPathFullyQualified($receipt.completed_run) -or
            [IO.Path]::GetFileName($receipt.completed_run) -cne $receipt.run_id) {
            throw 'M1_SOURCE_REJECTED: invalid invocation receipt'
        }
        return $receipt
    }
}

Invoke-Lab @("check-env")
Invoke-Lab @("validate-tasks")

foreach ($s in $Students) {
    $invocation = [Guid]::NewGuid().ToString('N')
    $m1 = Invoke-Lab @("m1", "--student", $s, "--k", "$K", "--print-run-path", "--invocation-id", $invocation) $invocation
    Invoke-Lab @("m2", "--student", $s, "--k", "$K", "--from-run", $m1.completed_run,
                 "--source-invocation", $invocation, "--source-run-id", $m1.run_id)
}
Write-Host "Done. See the reported instance experiment directories." -ForegroundColor Green
