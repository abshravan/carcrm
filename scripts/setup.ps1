<#
.SYNOPSIS
    One command from a fresh clone to an application you can click through.

.DESCRIPTION
    The Windows counterpart of scripts/setup.sh. Checks for Python, creates the
    virtual environment, installs the project, writes a .env with freshly
    generated secrets, brings up PostgreSQL, applies the migrations and fills
    the database with a workshop mid-week.

    Safe to run twice. It creates what is missing and leaves what is there — in
    particular it never overwrites an existing .env, because that file holds
    secrets this script generated and the database was migrated against.

.PARAMETER NoDemo
    Set up an empty database instead of seeding demo data.

.PARAMETER Reset
    Drop every table before migrating. This deletes all data.

.EXAMPLE
    .\scripts\setup.cmd

    The easiest way in. The .cmd wrapper sidesteps the execution policy, which
    otherwise refuses to run a .ps1 at all on a default Windows install.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -Reset

    The same thing spelled out, starting from an empty database.

.NOTES
    Works on Windows PowerShell 5.1 (the one that ships with Windows) and on
    PowerShell 7. Nothing here uses 7-only syntax.
#>

[CmdletBinding()]
param(
    [switch]$NoDemo,
    [switch]$Reset
)

$ErrorActionPreference = 'Stop'

# $PSScriptRoot\.. is the repository root. Everything below assumes it is the
# working directory: the application reads .env from wherever it is started.
Set-Location -LiteralPath (Join-Path $PSScriptRoot '..')
$RepoRoot = (Get-Location).Path

# $IsWindows does not exist in Windows PowerShell 5.1, where it is always true
# anyway. The branch also lets this script be smoke-tested under the PowerShell
# that runs on Linux and macOS.
$OnWindows = $true
if (Test-Path Variable:IsWindows) { $OnWindows = $IsWindows }
$VenvPython = if ($OnWindows) { '.venv\Scripts\python.exe' } else { '.venv/bin/python' }

# --- Output ---------------------------------------------------------------

function Write-Step { param([string]$Message) Write-Host ''; Write-Host '==> ' -ForegroundColor Green -NoNewline; Write-Host $Message -ForegroundColor White }
function Write-Info { param([string]$Message) Write-Host "    $Message" }
function Write-Warn { param([string]$Message) Write-Host '    ! ' -ForegroundColor Yellow -NoNewline; Write-Host $Message }

function Stop-WithError {
    param([string]$Message)
    Write-Host ''
    Write-Host 'Error: ' -ForegroundColor Red -NoNewline
    Write-Host $Message
    Write-Host ''
    exit 1
}

# Native commands do not honour $ErrorActionPreference — a non-zero exit is not
# a PowerShell error, and `2>&1` on a native command can itself throw when the
# preference is Stop. So every external call goes through here: output comes
# back as plain strings, and the exit code is checked explicitly by the caller.
# The bash version learned this the hard way, printing "Ready" after the seeding
# had crashed.
$script:LastToolExit = 0
function Invoke-Tool {
    param(
        [Parameter(Mandatory = $true)][string]$Exe,
        [string[]]$Arguments = @()
    )
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = & $Exe @Arguments 2>&1 | ForEach-Object { $_.ToString() }
        $script:LastToolExit = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    return $output
}

function Test-Command {
    param([string]$Name)
    return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

# --- Python ---------------------------------------------------------------

Write-Step 'Checking Python'

# Each candidate is an executable plus the arguments that select a version.
# `py` is the Windows launcher, which is how a machine with several Pythons
# picks one; `python` is the fallback for installs that skipped it.
$candidates = @(
    @{ Exe = 'py';      Args = @('-3.13') },
    @{ Exe = 'py';      Args = @('-3.12') },
    @{ Exe = 'py';      Args = @('-3.11') },
    @{ Exe = 'py';      Args = @('-3') },
    @{ Exe = 'python';  Args = @() },
    @{ Exe = 'python3'; Args = @() }
)

$Python = $null
$PythonArgs = @()
foreach ($candidate in $candidates) {
    if (-not (Test-Command $candidate.Exe)) { continue }

    # A bare `python` on Windows is often the Microsoft Store stub: it exists,
    # it is on PATH, and running it opens the Store instead of an interpreter.
    # Asking it for its version is the way to tell the difference.
    $probe = $candidate.Args + @('-c', 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)')
    Invoke-Tool -Exe $candidate.Exe -Arguments $probe | Out-Null
    if ($script:LastToolExit -eq 0) {
        $Python = $candidate.Exe
        $PythonArgs = $candidate.Args
        break
    }
}

if (-not $Python) {
    Stop-WithError ("Python 3.11 or newer is required, and none was found. " +
        "Install it from https://www.python.org/downloads/ — tick 'Add python.exe to PATH' " +
        "in the installer — then run this again.")
}

$version = (Invoke-Tool -Exe $Python -Arguments ($PythonArgs + @('--version'))) -join ' '
$invocation = (@($Python) + $PythonArgs) -join ' '
Write-Info "Using $version via '$invocation'"

# --- Virtual environment --------------------------------------------------

Write-Step 'Setting up the virtual environment'

if (-not (Test-Path -LiteralPath '.venv')) {
    Invoke-Tool -Exe $Python -Arguments ($PythonArgs + @('-m', 'venv', '.venv')) | Out-Null
    if ($script:LastToolExit -ne 0) { Stop-WithError 'Could not create .venv.' }
    Write-Info 'Created .venv'
} else {
    Write-Info '.venv already exists'
}

if (-not (Test-Path -LiteralPath $VenvPython)) {
    Stop-WithError ".venv exists but $VenvPython is missing. Delete the .venv folder and run this again."
}

Invoke-Tool -Exe $VenvPython -Arguments @('-m', 'pip', 'install', '--quiet', '--upgrade', 'pip') | Out-Null
Write-Info 'Installing the project and its dev dependencies (this takes a minute)'
$install = Invoke-Tool -Exe $VenvPython -Arguments @('-m', 'pip', 'install', '--quiet', '-e', '.[dev]')
if ($script:LastToolExit -ne 0) {
    $install | ForEach-Object { Write-Host $_ }
    Stop-WithError 'Dependency installation failed. The output above says why.'
}

# --- Configuration --------------------------------------------------------

Write-Step 'Configuring'

function Write-EnvFile {
    <# Writes .env as UTF-8 with no byte order mark.

    Set-Content -Encoding UTF8 writes a BOM on Windows PowerShell 5.1, and the
    BOM becomes part of the first key's name — so CARCRM_ENVIRONMENT silently
    stops being read while every other line works. #>
    param([string[]]$Lines)
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllLines((Join-Path $RepoRoot '.env'), $Lines, $utf8NoBom)
}

function New-Secret {
    $value = (Invoke-Tool -Exe $VenvPython -Arguments @('-c', 'import secrets; print(secrets.token_urlsafe(48))'))
    return ($value | Select-Object -First 1).Trim()
}

if (Test-Path -LiteralPath '.env') {
    Write-Info '.env already exists — leaving it alone'
    Write-Info 'Delete it and re-run if you want fresh secrets (the database will need resetting too)'
} else {
    $lines = Get-Content -LiteralPath '.env.example'

    # Generated here, never committed and never hardcoded. .env is gitignored.
    $jwtSecret = New-Secret
    $uiSecret = New-Secret
    $lines = $lines -replace '^CARCRM_JWT_SECRET_KEY=.*', "CARCRM_JWT_SECRET_KEY=$jwtSecret"
    $lines = $lines -replace '^CARCRM_UI_STORAGE_SECRET=.*', "CARCRM_UI_STORAGE_SECRET=$uiSecret"
    Write-EnvFile -Lines $lines
    Write-Info 'Wrote .env with two freshly generated secrets'

    Write-Warn 'CARCRM_DEFAULT_REGION is GB. If this workshop is not in the UK, change it'
    Write-Warn 'in .env now — it decides how phone numbers typed without a country code'
    Write-Warn 'are read, and getting it wrong creates duplicate customers silently.'
}

function Import-DotEnv {
    <# The equivalent of `set -a; . ./.env` — puts every setting in this
    process's environment so the tools below, and the app itself, see it. #>
    param([string]$Path)
    foreach ($line in (Get-Content -LiteralPath $Path)) {
        $trimmed = $line.Trim()
        if ($trimmed -eq '' -or $trimmed.StartsWith('#')) { continue }
        $split = $trimmed.IndexOf('=')
        if ($split -lt 1) { continue }

        $name = $trimmed.Substring(0, $split).Trim()
        $value = $trimmed.Substring($split + 1).Trim()

        # One layer of matching quotes comes off, so CARCRM_CORS_ORIGINS arrives
        # as the JSON array pydantic expects rather than a quoted string.
        if ($value.Length -ge 2) {
            $first = $value[0]
            $last = $value[$value.Length - 1]
            if (($first -eq "'" -and $last -eq "'") -or ($first -eq '"' -and $last -eq '"')) {
                $value = $value.Substring(1, $value.Length - 2)
            }
        }
        [Environment]::SetEnvironmentVariable($name, $value, 'Process')
    }
}

Import-DotEnv -Path (Join-Path $RepoRoot '.env')

function Get-EnvOrDefault {
    param([string]$Name, [string]$Default)
    $value = [Environment]::GetEnvironmentVariable($Name, 'Process')
    if ([string]::IsNullOrWhiteSpace($value)) { return $Default }
    return $value
}

$pgUser = Get-EnvOrDefault 'POSTGRES_USER' 'carcrm'
$pgPassword = Get-EnvOrDefault 'POSTGRES_PASSWORD' 'carcrm'
$pgDatabase = Get-EnvOrDefault 'POSTGRES_DB' 'carcrm'

# --- Database -------------------------------------------------------------

Write-Step 'Starting PostgreSQL'

# A native Windows install does not put psql on PATH. The EDB installer — the
# one python.org-style users end up with — leaves it here, so look before
# concluding PostgreSQL is missing.
if (-not (Test-Command 'pg_isready')) {
    $pgBin = Get-ChildItem -Path 'C:\Program Files\PostgreSQL\*\bin' -Directory -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending | Select-Object -First 1
    if ($pgBin) {
        $env:PATH = "$($pgBin.FullName);$env:PATH"
        Write-Info "Found PostgreSQL's tools at $($pgBin.FullName)"
    }
}

$DbMode = ''
$dockerUp = $false
if (Test-Command 'docker') {
    Invoke-Tool -Exe 'docker' -Arguments @('info') | Out-Null
    $dockerUp = ($script:LastToolExit -eq 0)
}

if ($dockerUp) {
    $DbMode = 'docker'
    Invoke-Tool -Exe 'docker' -Arguments @('compose', 'up', '-d', 'db') | Out-Null
    if ($script:LastToolExit -ne 0) { Stop-WithError 'docker compose up -d db failed' }
    Write-Info 'Started the postgres container'

    Write-Host '    Waiting for it to accept connections' -NoNewline
    $ready = $false
    for ($attempt = 1; $attempt -le 30; $attempt++) {
        Invoke-Tool -Exe 'docker' -Arguments @('compose', 'exec', '-T', 'db', 'pg_isready', '-U', $pgUser) | Out-Null
        if ($script:LastToolExit -eq 0) { Write-Host ' ready'; $ready = $true; break }
        Write-Host '.' -NoNewline
        Start-Sleep -Seconds 1
    }
    if (-not $ready) {
        Write-Host ''
        Stop-WithError 'The postgres container never became ready. Check: docker compose logs db'
    }
} elseif (Test-Command 'pg_isready') {
    Invoke-Tool -Exe 'pg_isready' -Arguments @('-q') | Out-Null
    if ($script:LastToolExit -ne 0) {
        Stop-WithError ('PostgreSQL is installed but not running. Start it from Services, ' +
            'or with: Start-Service postgresql-x64-16')
    }

    $DbMode = 'native'
    Write-Info 'Using the PostgreSQL already running on this machine'

    # A native install almost never has the role and database this app expects.
    $syncUrl = (Get-EnvOrDefault 'CARCRM_DATABASE_URL' '').Replace('postgresql+asyncpg', 'postgresql')
    $env:PGPASSWORD = $pgPassword
    Invoke-Tool -Exe 'psql' -Arguments @($syncUrl, '-c', 'SELECT 1') | Out-Null
    $canConnect = ($script:LastToolExit -eq 0)
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue

    if (-not $canConnect) {
        Write-Warn "Could not connect as $pgUser. Create the role and database with:"
        Write-Warn "  psql -U postgres -c ""CREATE USER $pgUser WITH PASSWORD '$pgPassword' CREATEDB"""
        Write-Warn "  psql -U postgres -c ""CREATE DATABASE $pgDatabase OWNER $pgUser"""
        Stop-WithError 'PostgreSQL is running but this application cannot log in to it.'
    }
} else {
    Stop-WithError ('No database. Either start Docker Desktop (this script will run one for you), ' +
        'or install PostgreSQL 16 from https://www.postgresql.org/download/windows/ and start it.')
}

if ($Reset) {
    Write-Step 'Resetting the database'
    Write-Warn 'Dropping every table — this deletes all data'
    $down = Invoke-Tool -Exe $VenvPython -Arguments @('-m', 'alembic', 'downgrade', 'base')
    if ($script:LastToolExit -ne 0) {
        $down | ForEach-Object { Write-Host $_ }
        Stop-WithError 'Could not drop the schema. The output above says why.'
    }
    Write-Info 'Done'
}

Write-Step 'Applying migrations'
$migrate = Invoke-Tool -Exe $VenvPython -Arguments @('-m', 'alembic', 'upgrade', 'head')
if ($script:LastToolExit -ne 0) {
    $migrate | ForEach-Object { Write-Host $_ }
    Stop-WithError 'Migrations failed. The output above says why.'
}
$applied = $migrate | Where-Object { $_ -match 'Running upgrade' }
if ($applied) { $applied | ForEach-Object { Write-Host $_ } } else { Write-Info 'Nothing to apply' }
Write-Info 'Schema is up to date'

# --- Demo data ------------------------------------------------------------

function Write-KioskToken {
    param([Parameter(Mandatory = $true)][string]$Token)
    $lines = Get-Content -LiteralPath '.env'
    if ($lines | Where-Object { $_ -match '^CARCRM_UI_KIOSK_TOKEN=' }) {
        $lines = $lines -replace '^CARCRM_UI_KIOSK_TOKEN=.*', "CARCRM_UI_KIOSK_TOKEN=$Token"
    } else {
        $lines = $lines + "CARCRM_UI_KIOSK_TOKEN=$Token"
    }
    Write-EnvFile -Lines $lines
    [Environment]::SetEnvironmentVariable('CARCRM_UI_KIOSK_TOKEN', $Token, 'Process')
}

if (-not $NoDemo) {
    Write-Step 'Creating demo data'
    # Prints the accounts, the password, the kiosk token and a tracking link.
    # Refuses outright if CARCRM_ENVIRONMENT is not a local one.
    $seed = Invoke-Tool -Exe $VenvPython -Arguments @('-m', 'backend.cli', 'seed-demo')
    if ($script:LastToolExit -ne 0) {
        $seed | ForEach-Object { Write-Host $_ }
        Stop-WithError 'Seeding failed. The traceback above says why.'
    }
    $seed | Where-Object { $_ -notmatch '^20[0-9][0-9]-' } | ForEach-Object { Write-Host $_ }

    # The kiosk reads its token from the environment, so without this the
    # terminal answers 403 and the first thing anyone tries looks broken. The
    # token is shown once at enrolment; writing it here is the only chance.
    # .env is gitignored, which is why a secret may be written to it at all.
    $tokenLine = $seed | Where-Object { $_ -match 'CARCRM_UI_KIOSK_TOKEN=' } | Select-Object -First 1
    if ($tokenLine) {
        Write-KioskToken -Token ($tokenLine -replace '^.*CARCRM_UI_KIOSK_TOKEN=', '').Trim()
        Write-Info 'Wrote the kiosk token to .env, so /kiosk works without any further setup'
    }
} else {
    Write-Step 'Skipping demo data'
    Write-Info 'Create the first account yourself with:'
    Write-Info "  $VenvPython -m backend.cli create-user ``"
    Write-Info "      --email you@example.com --full-name 'Your Name' --role owner"
}

# --- The kiosk terminal ---------------------------------------------------

# Runs whatever happened above, because the token in .env and the terminals in
# the database drift apart in ways nothing so far would notice: seeding is
# skipped on a re-run so it re-prints no token; -NoDemo enrols nothing at all;
# and a rebuilt database has never heard of the terminal. Each ends with the
# kiosk drawing its keypad and then refusing the customer who types into it.
Write-Step 'Checking the kiosk terminal'

Invoke-Tool -Exe $VenvPython -Arguments @('-m', 'backend.cli', 'kiosk-status') | Out-Null
if ($script:LastToolExit -eq 0) {
    Write-Info 'Enrolled, and its token is valid'
} else {
    Write-Warn 'The token in .env does not match any terminal on this server — re-enrolling'
    $enrol = Invoke-Tool -Exe $VenvPython -Arguments @(
        '-m', 'backend.cli', 'enrol-kiosk', '--name', 'Reception tablet', '--location', 'Front desk'
    )
    if ($script:LastToolExit -ne 0) {
        $enrol | ForEach-Object { Write-Host $_ }
        Stop-WithError 'Could not enrol a kiosk terminal. The output above says why.'
    }

    $match = [regex]::Match(($enrol -join "`n"), 'kiosk_[A-Za-z0-9_-]+')
    if (-not $match.Success) {
        $enrol | ForEach-Object { Write-Host $_ }
        Stop-WithError 'Enrolled a terminal but could not read its token from the output above.'
    }
    Write-KioskToken -Token $match.Value
    Write-Info 'Enrolled a new terminal and updated .env'
}

# --- Done -----------------------------------------------------------------

Write-Step 'Ready'
Write-Host @"
    Start the application with:

      .\scripts\run.cmd

    Then open:

      http://localhost:8080        the staff screens
      http://localhost:8080/kiosk  the customer terminal
      http://localhost:8000/docs   the API, with every endpoint documented

    Run the tests with:

      $VenvPython -m pytest

"@

if ($DbMode -eq 'docker') {
    Write-Info 'PostgreSQL is running in Docker. Stop it later with: docker compose down'
}
