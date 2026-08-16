<#
.SYNOPSIS
    Run the API and the UI together, in one window.

.DESCRIPTION
    The Windows counterpart of scripts/run.sh. Ctrl-C stops everything.

    This exists because the two processes have to be started with the same .env
    and torn down together — forgetting the second half leaves a UI talking to
    an API that is no longer there, which looks like a bug in the application
    rather than a stale terminal.

    Both processes log into this console. Their output is interleaved and not
    prefixed: uvicorn's lines start with INFO, NiceGUI's do not.

.PARAMETER What
    Which to start: Both (the default), Api, or Ui.

.PARAMETER Reload
    Restart the API when a source file changes.

.EXAMPLE
    .\scripts\run.cmd

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\run.ps1 -What Api -Reload
#>

[CmdletBinding()]
param(
    [ValidateSet('Both', 'Api', 'Ui')]
    [string]$What = 'Both',
    [switch]$Reload
)

$ErrorActionPreference = 'Stop'

Set-Location -LiteralPath (Join-Path $PSScriptRoot '..')
$RepoRoot = (Get-Location).Path

$OnWindows = $true
if (Test-Path Variable:IsWindows) { $OnWindows = $IsWindows }
$VenvPython = if ($OnWindows) { '.venv\Scripts\python.exe' } else { '.venv/bin/python' }

function Stop-WithError {
    param([string]$Message)
    Write-Host ''
    Write-Host 'Error: ' -ForegroundColor Red -NoNewline
    Write-Host $Message
    Write-Host ''
    exit 1
}

if (-not (Test-Path -LiteralPath $VenvPython)) { Stop-WithError 'No .venv. Run .\scripts\setup.cmd first.' }
if (-not (Test-Path -LiteralPath '.env')) { Stop-WithError 'No .env. Run .\scripts\setup.cmd first.' }

foreach ($line in (Get-Content -LiteralPath '.env')) {
    $trimmed = $line.Trim()
    if ($trimmed -eq '' -or $trimmed.StartsWith('#')) { continue }
    $split = $trimmed.IndexOf('=')
    if ($split -lt 1) { continue }
    $name = $trimmed.Substring(0, $split).Trim()
    $value = $trimmed.Substring($split + 1).Trim()
    if ($value.Length -ge 2) {
        $first = $value[0]
        $last = $value[$value.Length - 1]
        if (($first -eq "'" -and $last -eq "'") -or ($first -eq '"' -and $last -eq '"')) {
            $value = $value.Substring(1, $value.Length - 2)
        }
    }
    [Environment]::SetEnvironmentVariable($name, $value, 'Process')
}

function Get-EnvOrDefault {
    param([string]$Name, [string]$Default)
    $value = [Environment]::GetEnvironmentVariable($Name, 'Process')
    if ([string]::IsNullOrWhiteSpace($value)) { return $Default }
    return $value
}

$ApiHost = Get-EnvOrDefault 'CARCRM_HOST' '0.0.0.0'
$ApiPort = [int](Get-EnvOrDefault 'CARCRM_PORT' '8000')
$UiPort = [int](Get-EnvOrDefault 'CARCRM_UI_PORT' '8080')

function Test-PortFree {
    <# Attempts the bind rather than parsing the output of a tool that may not
    be installed. A guard that cannot run must fail, not pass quietly. #>
    param([int]$Port)
    $listener = $null
    try {
        $listener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Any, $Port)
        $listener.Start()
        return $true
    } catch {
        return $false
    } finally {
        if ($listener) { try { $listener.Stop() } catch { } }
    }
}

# Kill the whole tree on the way out. Without this, Ctrl-C stops the script and
# leaves uvicorn holding port 8000, so the next run fails with "address already
# in use" and no obvious cause. --reload adds a reloader child, which is why
# this kills the tree rather than the one process we started.
$Started = New-Object System.Collections.ArrayList

function Stop-Everything {
    foreach ($process in $Started) {
        if ($null -eq $process) { continue }
        try { if ($process.HasExited) { continue } } catch { continue }
        try {
            if ($OnWindows) {
                & taskkill.exe /PID $process.Id /T /F 2>&1 | Out-Null
            } else {
                $process.Kill()
            }
        } catch { }
    }
    Write-Host ''
    Write-Host 'Stopped.' -ForegroundColor White
}

function Start-Component {
    param([string]$Name, [int]$Port, [string]$Url, [string]$Note, [string[]]$Arguments)

    # No cleanup here: this runs inside the try below, whose finally stops
    # anything already started — including the API when it is the UI's port that
    # is taken. Calling Stop-Everything here as well only printed "Stopped."
    # twice, once before the error explaining what went wrong.
    if (-not (Test-PortFree -Port $Port)) {
        Stop-WithError "Port $Port is already in use. Something else is running — stop it first."
    }

    Write-Host '==> ' -ForegroundColor Green -NoNewline
    Write-Host ("{0,-8}" -f $Name) -ForegroundColor White -NoNewline
    Write-Host " $Url  ($Note)"

    $process = Start-Process -FilePath $VenvPython -ArgumentList $Arguments `
        -WorkingDirectory $RepoRoot -NoNewWindow -PassThru
    [void]$Started.Add($process)
}

$apiArguments = @('-m', 'uvicorn', 'backend.main:create_app', '--factory', '--host', $ApiHost, '--port', "$ApiPort")
if ($Reload) { $apiArguments += '--reload' }

try {
    if ($What -eq 'Both' -or $What -eq 'Api') {
        Start-Component -Name 'API' -Port $ApiPort -Url "http://localhost:$ApiPort" `
            -Note 'docs at /docs' -Arguments $apiArguments
    }
    if ($What -eq 'Both') {
        # A moment's head start so the UI's first health check finds the API up
        # and the landing page does not open on "API unavailable".
        Start-Sleep -Seconds 2
    }
    if ($What -eq 'Both' -or $What -eq 'Ui') {
        Start-Component -Name 'UI' -Port $UiPort -Url "http://localhost:$UiPort" `
            -Note 'kiosk at /kiosk' -Arguments @('-m', 'frontend.main')
    }

    Write-Host ''
    Write-Host '    Ctrl-C stops everything.'
    Write-Host ''

    # Ctrl-C raises a terminating stop here, and the finally block below does the
    # cleanup. Polling rather than Wait-Process so that one process falling over
    # takes the other down with it instead of leaving half a system running.
    while ($true) {
        $dead = $Started | Where-Object { $_.HasExited }
        if ($dead) { break }
        Start-Sleep -Milliseconds 400
    }
} finally {
    Stop-Everything
}
