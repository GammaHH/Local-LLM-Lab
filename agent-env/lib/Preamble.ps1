<#
    OB-SF Local Agent Environment V2 - PowerShell run preamble.

    Dot-source this at the start of every automated PowerShell run:
        . 'D:\OB-SF-Subclass\開發資料\local-agent-env-v2\lib\Preamble.ps1'

    It fixes the measured root cause of this machine's UTF-8 decoding failures:
    the system ANSI/OEM code page is 950 (Big5), so [Console]::OutputEncoding is
    big5 and UTF-8 bytes written by native processes are decoded as Big5.
    It changes the current process only. It never touches the machine code page,
    ExecutionPolicy, or any registry value.
#>

Set-StrictMode -Version 3.0

$script:ObsfPreambleApplied = [ordered]@{}

# 1. UTF-8 for this process: console decode, native pipe encode, and the
#    default encoding used by Out-File / Set-Content / Export-Csv.
$script:ObsfPreambleApplied['ConsoleOutputEncodingBefore'] = [Console]::OutputEncoding.WebName
try {
    $utf8NoBom = New-Object System.Text.UTF8Encoding $false
    [Console]::OutputEncoding = $utf8NoBom
    [Console]::InputEncoding  = $utf8NoBom
    $global:OutputEncoding    = $utf8NoBom
    $PSDefaultParameterValues['*:Encoding'] = 'utf8NoBOM'
    $script:ObsfPreambleApplied['ConsoleOutputEncodingAfter'] = [Console]::OutputEncoding.WebName
} catch {
    # A redirected or absent console can refuse the assignment. Record it; do
    # not pretend the fix was applied.
    $script:ObsfPreambleApplied['ConsoleOutputEncodingAfter'] = "FAILED: $($_.Exception.Message)"
}

# 2. Never let a native process's stderr hijack control flow. Global AGENTS.md
#    policy on this machine: stderr is not failure; the exit code is.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

# 3. Stable, parseable output: no ANSI escapes, no progress bars in logs.
$ProgressPreference = 'SilentlyContinue'
try { $PSStyle.OutputRendering = 'PlainText' } catch { }

function Get-ObsfPreambleState {
    <# Returns what the preamble actually changed, for the evidence record. #>
    [CmdletBinding()] param()

    # try/catch is a statement, not an expression, in PowerShell: resolve the
    # optional values first and only then build the hashtable.
    $rendering = 'unavailable'
    try { $rendering = $PSStyle.OutputRendering.ToString() } catch { }
    $acp = $null
    try { $acp = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Nls\CodePage').ACP } catch { }

    [pscustomobject]([ordered]@{
        PSVersion                 = $PSVersionTable.PSVersion.ToString()
        PSEdition                 = $PSVersionTable.PSEdition
        PwshPath                  = (Get-Process -Id $PID).Path
        ConsoleOutputEncoding     = [Console]::OutputEncoding.WebName
        ConsoleInputEncoding      = [Console]::InputEncoding.WebName
        OutputEncodingVariable    = $OutputEncoding.WebName
        SystemACP                 = $acp
        ErrorActionPreference     = $ErrorActionPreference.ToString()
        NativeErrorActionHonoured = $PSNativeCommandUseErrorActionPreference
        OutputRendering           = $rendering
        Applied                   = $script:ObsfPreambleApplied
    })
}

function Invoke-ObsfNativeProcess {
    <#
        .SYNOPSIS
        Runs a native executable, or a .bat/.cmd launcher, with stdout and
        stderr captured to separate files and the exit code read only after
        confirmed completion.

        .DESCRIPTION
        Required by the global AGENTS.md rule: never invoke a .bat or .cmd
        launcher through PowerShell's call operator, and never compensate with
        error-action settings or PowerShell redirection. A .bat/.cmd target is
        run through an explicit cmd.exe child process.

        Returns an object carrying Completed, ExitCode, StdoutPath, StderrPath
        and the two logs' sizes. It never treats stderr content as failure and
        never reuses an exit code from an earlier call.
    #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$FilePath,
        [string[]]$ArgumentList = @(),
        [Parameter(Mandatory)][string]$StdoutPath,
        [Parameter(Mandatory)][string]$StderrPath,
        [string]$WorkingDirectory
    )

    $exitCode  = $null      # run-specific, never inherited
    $completed = $false

    foreach ($p in @($StdoutPath, $StderrPath)) {
        $dir = Split-Path -LiteralPath $p -Parent
        if ($dir -and -not (Test-Path -LiteralPath $dir)) {
            New-Item -ItemType Directory -Path $dir -Force | Out-Null
        }
        if (Test-Path -LiteralPath $p) {
            throw "Refusing to reuse an existing log path: $p. Use a timestamped name."
        }
    }

    $isBatch = $FilePath -match '\.(bat|cmd)$'
    $startArgs = @{
        Wait                   = $true
        PassThru               = $true
        NoNewWindow            = $true
        RedirectStandardOutput = $StdoutPath
        RedirectStandardError  = $StderrPath
    }
    if ($WorkingDirectory) { $startArgs['WorkingDirectory'] = $WorkingDirectory }

    if ($isBatch) {
        $quoted = @($FilePath) + $ArgumentList | ForEach-Object {
            if ($_ -match '[\s&|<>^"]') { '"' + ($_ -replace '"', '""') + '"' } else { $_ }
        }
        $startArgs['FilePath']     = $env:ComSpec
        $startArgs['ArgumentList'] = @('/d', '/s', '/c', ($quoted -join ' '))
    } else {
        $startArgs['FilePath'] = $FilePath
        if ($ArgumentList.Count -gt 0) { $startArgs['ArgumentList'] = $ArgumentList }
    }

    $proc = Start-Process @startArgs
    $completed = $true
    $exitCode  = $proc.ExitCode

    [pscustomobject]([ordered]@{
        FilePath     = $FilePath
        LaunchedVia  = if ($isBatch) { 'cmd.exe' } else { 'direct' }
        Completed    = $completed
        ExitCode     = $exitCode
        StdoutPath   = $StdoutPath
        StderrPath   = $StderrPath
        StdoutBytes  = (Get-Item -LiteralPath $StdoutPath).Length
        StderrBytes  = (Get-Item -LiteralPath $StderrPath).Length
    })
}
