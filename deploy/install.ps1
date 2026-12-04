<#
.SYNOPSIS
  Install or upgrade PipeCrate with Docker Compose on Windows.

.DESCRIPTION
  Does what deploy/install.sh does: on the first run it creates deploy\.env from
  deploy\.env.example with generated passwords; later runs keep it and append settings
  that a new version added. Then it builds the images and starts everything.
  Safe to run again: settings and data are kept.

  Needs Docker Desktop with the WSL 2 engine and Linux containers. Works in Windows
  PowerShell 5.1 and PowerShell 7.

.PARAMETER NoStart
  Only create or update deploy\.env (to change settings before starting).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File deploy\install.ps1
#>
[CmdletBinding()]
param([switch]$NoStart)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0
# Paths are built from the script's folder: the script must not change the folder of the
# PowerShell window it runs in.
$EnvFile = Join-Path $PSScriptRoot '.env'

$Utf8 = New-Object System.Text.UTF8Encoding($false) # Compose does not accept a BOM
$Alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789'
$Random = [System.Security.Cryptography.RandomNumberGenerator]::Create()

function New-Secret {
  # 32 letters and digits from a cryptographic source, without modulo bias.
  $text = New-Object System.Text.StringBuilder
  $bytes = New-Object byte[] 64
  while ($text.Length -lt 32) {
    $Random.GetBytes($bytes)
    foreach ($b in $bytes) {
      if ($b -lt 248 -and $text.Length -lt 32) { [void]$text.Append($Alphabet[$b % 62]) }
    }
  }
  $text.ToString()
}

function Get-Filled([string]$Line) {
  if ($Line -match '^(.*)=__GENERATE__$') { return "$($Matches[1])=$(New-Secret)" }
  $Line
}

function Read-Lines([string]$Path) {
  # Splits on LF or CRLF, so the file's line endings do not matter.
  [System.IO.File]::ReadAllLines((Join-Path $PSScriptRoot $Path), $Utf8)
}

function Write-Lines([string]$Path, [string[]]$Lines, [switch]$Append) {
  $text = ($Lines -join "`n") + "`n"
  $full = Join-Path $PSScriptRoot $Path
  if ($Append) { [System.IO.File]::AppendAllText($full, $text, $Utf8) }
  else { [System.IO.File]::WriteAllText($full, $text, $Utf8) }
}

function Invoke-Native([scriptblock]$Command, [switch]$Quiet) {
  # Windows PowerShell 5.1 turns a native command's error output into a terminating error
  # when ErrorActionPreference is Stop; run native commands with Continue and check the
  # exit code instead.
  $previous = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  try {
    if ($Quiet) { & $Command *> $null } else { & $Command }
    $LASTEXITCODE
  } finally { $ErrorActionPreference = $previous }
}

function Protect-File([string]$Path) {
  # Like mode 600: only the current user can read the file. Not fatal if it fails.
  try {
    $me = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    $null = & icacls.exe $Path /inheritance:r /grant:r "${me}:(R,W)" 2>&1
  } catch { Write-Warning "Could not restrict access to deploy\.env: $_" }
}

# -- Docker ---------------------------------------------------------------------------
if (-not $NoStart) {
  if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Docker is required. Install Docker Desktop: https://docs.docker.com/desktop/setup/install/windows-install/'
  }
  if ((Invoke-Native { docker compose version } -Quiet) -ne 0) {
    throw 'Docker Compose v2 is required (it comes with Docker Desktop).'
  }
  if ((Invoke-Native { docker info } -Quiet) -ne 0) {
    throw 'Docker is not running. Start Docker Desktop, wait until it says "Engine running", then run this again.'
  }
  $previous = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  $os = (& docker info --format '{{.OSType}}' 2>$null | Out-String).Trim()
  $ErrorActionPreference = $previous
  if ($os -and $os -ne 'linux') {
    throw 'Docker Desktop is set to Windows containers. Right-click its icon, choose "Switch to Linux containers...", then run this again.'
  }
}

# -- Settings -------------------------------------------------------------------------
if (-not (Test-Path -LiteralPath $EnvFile)) {
  Write-Lines '.env' @(Read-Lines '.env.example' | ForEach-Object { Get-Filled $_ })
  Protect-File $EnvFile
  Write-Host 'Created deploy\.env with generated passwords. Do not commit it.'
} else {
  $present = @{}
  foreach ($line in (Read-Lines '.env')) {
    if ($line -match '^([A-Z][A-Z0-9_]*)=') { $present[$Matches[1]] = $true }
  }
  $added = @()
  $lines = @()
  foreach ($line in (Read-Lines '.env.example')) {
    if ($line -notmatch '^([A-Z][A-Z0-9_]*)=') { continue }
    $key = $Matches[1]
    if ($present.ContainsKey($key)) { continue }
    $lines += Get-Filled $line
    $added += $key
  }
  if ($added.Count -gt 0) {
    Write-Lines '.env' (@('', '# Added by install.ps1') + $lines) -Append
    Write-Host "Added to deploy\.env: $($added -join ' ')"
  }
}

if ($NoStart) {
  Write-Host 'deploy\.env is ready. Start PipeCrate with: powershell -ExecutionPolicy Bypass -File deploy\install.ps1'
  exit 0
}

# -- Start ----------------------------------------------------------------------------
$files = @('-f', (Join-Path $PSScriptRoot 'compose.yaml'))
$override = Join-Path $PSScriptRoot 'compose.override.yaml'
if (Test-Path -LiteralPath $override) { $files += @('-f', $override) }
$code = Invoke-Native { docker compose --env-file $EnvFile @files up -d --build --wait }
if ($code -ne 0) {
  throw "Docker Compose could not start PipeCrate (exit code $code). See the messages above; 'docker compose -f deploy/compose.yaml --env-file deploy/.env logs' shows more."
}

$port = '8070'
foreach ($line in (Read-Lines '.env')) {
  if ($line -match '^PIPECRATE_PORT=(\d+)\s*$') { $port = $Matches[1] }
}
Write-Host ''
Write-Host "PipeCrate is running: http://127.0.0.1:$port"
Write-Host 'Sign in as admin. The password is PIPECRATE_ADMIN_PASSWORD in deploy\.env.'
