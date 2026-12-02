<#
    .SYNOPSIS
    Separates artifact validation from runtime acceptance for a Paper plugin and
    emits one verdict per category, never a merged one.

    .DESCRIPTION
    The reference failure conflated "the JAR is built and placed" with "the
    plugin loaded". This gate makes that impossible to report by accident:

      * ArtifactVerdict covers only what is checkable with the server stopped -
        existence, hash, archive structure, plugin.yml fields, api-version.
      * RuntimeVerdict is NOT_PERFORMED unless a server log from a start that
        happened after the JAR's last write is supplied and shows this plugin
        enabling.

    It never starts, stops or modifies the server, and never copies a JAR.
    Default mode is inspection only.

    .EXAMPLE
    pwsh -NoProfile -File .\Test-PluginAcceptance.ps1 `
        -JarPath 'D:\OB-SF-Subclass\開發資料\logs\furnace-proof-build-20261202-203315-369\ObsfFurnaceProof.jar'

    .EXAMPLE
    # Runtime acceptance, once a restart has legitimately happened:
    pwsh -NoProfile -File .\Test-PluginAcceptance.ps1 -JarPath $jar -ServerLog 'D:\SF5-TestServer\logs\latest.log'
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$JarPath,
    [string]$ServerLog,
    [string]$PluginsDirectory = $ObsfPaths.PaperPluginsDir,
    [string]$ServerVersionFile = (Join-Path $ObsfPaths.PaperServerRoot 'version_history.json')
)

. (Join-Path $PSScriptRoot '..\lib\Preamble.ps1')
. (Join-Path $PSScriptRoot '..\lib\Paths.ps1')
$ObsfPaths = Get-ObsfPaths

if (-not (Test-Path -LiteralPath $JarPath)) { throw "JAR not found: $JarPath" }

$artifactChecks = [System.Collections.Generic.List[object]]::new()
function Add-Check {
    param([string]$Id, [bool]$Pass, [string]$Detail)
    $artifactChecks.Add([ordered]@{ id = $Id; pass = $Pass; detail = $Detail })
}

$jar = Get-Item -LiteralPath $JarPath
$sha = (Get-FileHash -LiteralPath $JarPath -Algorithm SHA256).Hash.ToLower()
Add-Check 'jar.exists' $true "$($jar.FullName) ($($jar.Length) bytes, written $($jar.LastWriteTimeUtc.ToString('o')))"
Add-Check 'jar.nonEmpty' ($jar.Length -gt 0) "$($jar.Length) bytes"

# ---------------------------------------------------------- archive contents
Add-Type -AssemblyName System.IO.Compression.FileSystem
$entries = @()
$pluginYmlText = $null
$zip = $null
try {
    $zip = [IO.Compression.ZipFile]::OpenRead($jar.FullName)
    $entries = @($zip.Entries | Select-Object -ExpandProperty FullName)
    $ymlEntry = $zip.GetEntry('plugin.yml')
    if ($ymlEntry) {
        $stream = $ymlEntry.Open()
        try {
            $ms = New-Object IO.MemoryStream
            $stream.CopyTo($ms)
            $pluginYmlText = [Text.Encoding]::UTF8.GetString($ms.ToArray())
        } finally { $stream.Dispose() }
    }
} finally {
    if ($zip) { $zip.Dispose() }
}

Add-Check 'archive.opens' ($entries.Count -gt 0) "$($entries.Count) entries"
Add-Check 'archive.hasPluginYml' ([bool]$pluginYmlText) 'plugin.yml at archive root'

# plugin.yml is YAML, but the fields this gate needs are flat scalars, so they
# are read with explicit patterns rather than by taking a YAML dependency.
$fields = [ordered]@{}
if ($pluginYmlText) {
    foreach ($key in @('name', 'version', 'main', 'api-version', 'depend')) {
        $m = [regex]::Match($pluginYmlText, "(?m)^\s*$([regex]::Escape($key))\s*:\s*(?<v>.+?)\s*$")
        if ($m.Success) { $fields[$key] = $m.Groups['v'].Value.Trim(("'", '"')) }
    }
}
Add-Check 'yml.hasName' ($fields.Contains('name')) ("name=" + $fields['name'])
Add-Check 'yml.hasMain' ($fields.Contains('main')) ("main=" + $fields['main'])
Add-Check 'yml.hasApiVersion' ($fields.Contains('api-version')) ("api-version=" + $fields['api-version'])

# The declared main class must actually be in the archive, otherwise the server
# accepts the file and then fails at enable time.
$mainOk = $false
$mainDetail = 'main not declared'
if ($fields.Contains('main')) {
    $expected = ($fields['main'] -replace '\.', '/') + '.class'
    $mainOk = $entries -contains $expected
    # `if` is only usable as an assignment right-hand side, not as an operand,
    # so the branch is resolved into a variable first.
    $mainState  = 'ABSENT'
    if ($mainOk) { $mainState = 'present' }
    $mainDetail = "expected entry $expected : $mainState"
}
Add-Check 'yml.mainClassPresent' $mainOk $mainDetail

# api-version must not exceed the server's Minecraft version.
$serverVersion = $null
if (Test-Path -LiteralPath $ServerVersionFile) {
    $serverVersion = (Get-Content -LiteralPath $ServerVersionFile -Raw | ConvertFrom-Json).currentVersion
}
$apiOk = $false
$apiDetail = 'not comparable'
if ($fields.Contains('api-version') -and $serverVersion) {
    $mcMatch = [regex]::Match($serverVersion, 'MC:\s*(?<mc>[\d.]+)')
    if ($mcMatch.Success) {
        $declared = [version]($fields['api-version'])
        $serverMc = [version]($mcMatch.Groups['mc'].Value)
        $apiOk = ($declared -le $serverMc)
        $apiDetail = "declared $declared vs server MC $serverMc"
    }
}
Add-Check 'yml.apiVersionNotAboveServer' $apiOk $apiDetail

# ------------------------------------------------- placement (informational)
$deployTarget = Join-Path $PluginsDirectory $jar.Name
$deployed = Test-Path -LiteralPath $deployTarget
$deployedSha = $null
if ($deployed) { $deployedSha = (Get-FileHash -LiteralPath $deployTarget -Algorithm SHA256).Hash.ToLower() }

$sameName = @()
if ($fields.Contains('name') -and (Test-Path -LiteralPath $PluginsDirectory)) {
    foreach ($candidate in Get-ChildItem -LiteralPath $PluginsDirectory -File -Filter '*.jar') {
        $z = $null
        try {
            $z = [IO.Compression.ZipFile]::OpenRead($candidate.FullName)
            $e = $z.GetEntry('plugin.yml')
            if ($e) {
                $s = $e.Open()
                try {
                    $ms = New-Object IO.MemoryStream; $s.CopyTo($ms)
                    $t = [Text.Encoding]::UTF8.GetString($ms.ToArray())
                    $nm = [regex]::Match($t, "(?m)^\s*name\s*:\s*(?<v>.+?)\s*$")
                    if ($nm.Success -and $nm.Groups['v'].Value.Trim(("'", '"')) -eq $fields['name']) {
                        $sameName += $candidate.Name
                    }
                } finally { $s.Dispose() }
            }
        } catch { } finally { if ($z) { $z.Dispose() } }
    }
}

$artifactPass = -not ($artifactChecks | Where-Object { -not $_.pass })
$artifactVerdict = if ($artifactPass) { 'ARTIFACT_VALIDATED' } else { 'ARTIFACT_INVALID' }

# ------------------------------------------------------- runtime acceptance
$runtime = [ordered]@{
    verdict  = 'NOT_PERFORMED'
    reason   = 'no server log supplied; this gate never starts the server'
    evidence = $null
}

if ($ServerLog) {
    if (-not (Test-Path -LiteralPath $ServerLog)) {
        $runtime['verdict'] = 'NOT_PERFORMED'
        $runtime['reason']  = "server log not found: $ServerLog"
    } else {
        $log     = Get-Item -LiteralPath $ServerLog
        $logText = Get-Content -LiteralPath $ServerLog -Raw
        $name    = $fields['name']

        # The log must be newer than the JAR, or it describes a start that never
        # saw this build.
        $logNewerThanJar = $log.LastWriteTimeUtc -gt $jar.LastWriteTimeUtc
        # @() is required: a single match returns a scalar, and Set-StrictMode
        # 3.0 then rejects .Count on it.
        $enabling = @([regex]::Matches($logText, "(?m)^.*Enabling\s+$([regex]::Escape($name)).*$") | ForEach-Object { $_.Value.Trim() })
        $failures = @([regex]::Matches($logText,
            "(?m)^.*(ClassNotFoundException|UnknownDependencyException|Invalid plugin\.yml|Could not load).*$([regex]::Escape($name)).*$|" +
            "(?m)^.*$([regex]::Escape($name)).*(ClassNotFoundException|UnknownDependencyException|Invalid plugin\.yml|Could not load).*$"
        ) | ForEach-Object { $_.Value.Trim() })
        $doneLine = [regex]::Match($logText, '(?m)^.*Done \([^)]*\)! For help, type "?help"?.*$')

        $runtimeOk = $logNewerThanJar -and $enabling.Count -gt 0 -and $failures.Count -eq 0 -and $doneLine.Success
        $runtime['verdict'] = if ($runtimeOk) { 'RUNTIME_ACCEPTED' } else { 'RUNTIME_NOT_ACCEPTED' }
        $runtime['reason']  = if ($runtimeOk) { 'plugin enabled in a start that post-dates this JAR, no load failures, server reached Done' }
                              else { 'see evidence: one or more required runtime signals missing' }
        $runtime['evidence'] = [ordered]@{
            serverLog           = $log.FullName
            logLastWriteUtc     = $log.LastWriteTimeUtc.ToString('o')
            jarLastWriteUtc     = $jar.LastWriteTimeUtc.ToString('o')
            logNewerThanJar     = $logNewerThanJar
            enablingLines       = @($enabling)
            loadFailureLines    = @($failures)
            serverReachedDone   = $doneLine.Success
        }
    }
}

$report = [ordered]@{
    schema          = 'obsf-plugin-acceptance/v1'
    evaluatedAt     = (Get-Date).ToUniversalTime().ToString('o')
    jar             = [ordered]@{ path = $jar.FullName; bytes = $jar.Length; sha256 = $sha
                                 lastWriteUtc = $jar.LastWriteTimeUtc.ToString('o') }
    pluginYml       = $fields
    archiveEntries  = $entries
    placement       = [ordered]@{
        validDeployTarget     = $deployTarget
        presentAtTarget       = $deployed
        targetSha256          = $deployedSha
        sameHashAsSource      = ($deployed -and $deployedSha -eq $sha)
        jarsDeclaringSameName = @($sameName)
        note                  = 'placement is informational; it is neither artifact validity nor runtime acceptance'
    }
    artifactVerdict = $artifactVerdict
    artifactChecks  = $artifactChecks
    runtime         = $runtime
}

$report | ConvertTo-Json -Depth 8

Write-Host ''
Write-Host "ARTIFACT: $artifactVerdict"
Write-Host "RUNTIME:  $($runtime['verdict']) - $($runtime['reason'])"
if ($sameName.Count -gt 1) {
    Write-Host "WARNING: $($sameName.Count) JARs in plugins\ declare plugin name '$($fields['name'])': $($sameName -join ', ')"
}
if ($artifactPass -and $runtime['verdict'] -ne 'RUNTIME_ACCEPTED') {
    Write-Host 'Report this as: artifact validated, runtime acceptance not performed. Do not write "deployed and working".'
}
exit 0
