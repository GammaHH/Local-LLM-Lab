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
    param([string[]]$LabArgs)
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
        $path = ($lastLine | ConvertFrom-Json -ErrorAction Stop).completed_run
        if (-not $path -or -not [IO.Path]::IsPathFullyQualified($path) -or
            -not (Test-Path -LiteralPath (Join-Path $path 'attempts.jsonl') -PathType Leaf)) {
            throw 'No completed M1 attempt log'
        }
        return $path
    }
}

Invoke-Lab @("check-env")
Invoke-Lab @("validate-tasks")

foreach ($s in $Students) {
    $m1 = Invoke-Lab @("m1", "--student", $s, "--k", "$K", "--print-run-path")
    Invoke-Lab @("m2", "--student", $s, "--from-run", $m1)
}
Write-Host "Done. See the reported instance experiment directories." -ForegroundColor Green
