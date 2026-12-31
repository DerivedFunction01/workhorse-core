# bootstrap-host.ps1 - the one-time host act for the dedicated venue distro
# (spec 2026-12-31, form (a), setup steps 1-3). The PowerShell form of
# bootstrap-host.sh: run once in PowerShell on the host, from this folder
# in the Windows-side checkout. Creates the distro as its own instance
# with a capped, sparse virtual disk, plants the venue key, and runs the
# in-distro setup. Idempotent: an existing distro skips the import and
# re-runs setup. Reinstall is a lifecycle act of the same script:
# $env:VENUE_REINSTALL = "1" unregisters the existing distro (deleting
# its virtual disk) and imports fresh. After it completes, venue-up.ps1
# is the only startup act the venue needs.
#
# Every path in this script is a Windows path and every act is issued to
# wsl.exe from Windows. The install dir is created by the import itself;
# no in-distro shell ever makes it (making a Windows path from WSL bash
# is what planted the literal-named junk directory this form replaces).
# The keeper is not staged: it lives on the Windows side as keeper.ps1.
# setup-in-distro.sh's keeper-install portion is superseded by it and is
# stripped at landing (see PLACEMENT.md).
$ErrorActionPreference = "Stop"
# Native acts are judged by exit code alone (Assert-Native): a
# wsl.exe warning on stderr is not a failure of the act.
$PSNativeCommandUseErrorActionPreference = $false

$Distro    = if ($env:VENUE_DISTRO)       { $env:VENUE_DISTRO }       else { "venue-ubuntu" }
$Reinstall = if ($env:VENUE_REINSTALL)    { $env:VENUE_REINSTALL }    else { "0" }
$InstallDir = if ($env:VENUE_INSTALL_DIR) { $env:VENUE_INSTALL_DIR }  else { Join-Path $env:USERPROFILE "venue-distro" }
$VhdCap    = if ($env:VENUE_VHD_CAP_GB)   { $env:VENUE_VHD_CAP_GB }   else { "64G" }
$ImageUrl  = if ($env:VENUE_IMAGE_URL)    { $env:VENUE_IMAGE_URL }    else { "https://cloud-images.ubuntu.com/wsl/releases/24.04/current/ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz" }
$Here = $PSScriptRoot
$Work = Join-Path $Here ".bootstrap-work"
# Only the work dir is made here: the install dir is a Windows path the
# import itself creates.
New-Item -ItemType Directory -Force -Path $Work | Out-Null

# The venue public key (public material; the private half never leaves
# the VM's key store).
$VenuePub = Join-Path $Work "venue.pub"
Set-Content -LiteralPath $VenuePub -Encoding Ascii -Value `
  "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIG/pl7xvpkzYVuh8fkuQVthZHGyEm6qxcF1imWw1VWS5 muse-vm-venue"

function Assert-Native {
  param([string]$What)
  if ($LASTEXITCODE -ne 0) { throw "$What failed with exit code $LASTEXITCODE" }
}

function Invoke-Native {
  # Native acts run under a local Continue preference and are
  # judged by exit code alone: under the Stop preference a
  # native command's stderr is terminating on Windows
  # PowerShell 5.1 even redirected, and the 7.x preference
  # variable does not exist there.
  param([string]$Exe, [string[]]$Arguments, [switch]$Capture)
  $prev = $ErrorActionPreference
  $ErrorActionPreference = "Continue"
  try {
    if ($Capture) { return @(& $Exe @Arguments 2>$null) }
    & $Exe @Arguments 2>$null | Out-Null
  } finally {
    $ErrorActionPreference = $prev
  }
}

function Get-WslDistroNames {
  $raw = (Invoke-Native "wsl.exe" @("-l", "-q") -Capture) -join "`n"
  if (-not $raw) { return @() }
  return @($raw -replace "`0", "" -split "`r?`n" |
    ForEach-Object { $_.Trim() } | Where-Object { $_ -ne "" })
}

function ConvertTo-WslPath {
  param([string]$WindowsPath)
  if ($WindowsPath -match '^([A-Za-z]):\\(.*)$') {
    return "/mnt/$($Matches[1].ToLower())/$($Matches[2] -replace '\\', '/')"
  }
  throw "cannot express path in the distro: $WindowsPath"
}

function Set-WslIdleTimeoutsOff {
  # The distro idle-stop is the venue's silent-death mechanism: the
  # instance timer powers a distro off ~15 s after the last
  # Windows-side session ends, systemd services notwithstanding,
  # and the VM timer alone does not prevent it. Both are disabled
  # in the host .wslconfig, merged so standing settings survive.
  $path = Join-Path $env:USERPROFILE ".wslconfig"
  $want = [ordered]@{
    "general" = [ordered]@{ "instanceIdleTimeout" = "-1" }
    "wsl2"    = [ordered]@{ "vmIdleTimeout" = "-1" }
  }
  $lines = @()
  if (Test-Path -LiteralPath $path) { $lines = @(Get-Content -LiteralPath $path) }
  foreach ($section in $want.Keys) {
    foreach ($key in $want[$section].Keys) {
      $value = $want[$section][$key]
      $inSection = $false; $done = $false; $out = @()
      foreach ($line in $lines) {
        if ($line -match '^\s*\[(.+)\]\s*$') {
          if ($inSection -and -not $done) { $out += "$key=$value"; $done = $true }
          $inSection = ($Matches[1].Trim() -eq $section)
        } elseif ($inSection -and $line -match "^\s*$([regex]::Escape($key))\s*=") {
          if (-not $done) { $out += "$key=$value"; $done = $true }
          continue
        }
        $out += $line
      }
      if ($inSection -and -not $done) { $out += "$key=$value"; $done = $true }
      if (-not $done) { $out += "[$section]"; $out += "$key=$value" }
      $lines = $out
    }
  }
  Set-Content -LiteralPath $path -Encoding Ascii -Value $lines
}

# Host WSL configuration first, with a shutdown so every boot in
# this run reads it: a woken venue must stay up, not idle-stop.
Set-WslIdleTimeoutsOff
Invoke-Native "wsl.exe" @("--shutdown")

$Exists = (Get-WslDistroNames) -contains $Distro
if ($Reinstall -eq "1" -and $Exists) {
  Write-Host "reinstall: unregistering existing distro $Distro (its virtual disk is deleted)..."
  Invoke-Native "wsl.exe" @("--terminate", $Distro)
  Invoke-Native "wsl.exe" @("--unregister", $Distro)
  Assert-Native "wsl --unregister $Distro"
  # An unregister can leave the disk file behind; the import needs the
  # install dir free of it.
  if (Test-Path -LiteralPath $InstallDir) {
    Get-ChildItem -LiteralPath $InstallDir -Filter *.vhdx -ErrorAction SilentlyContinue |
      Remove-Item -Force
  }
  $Exists = $false
}
if (-not $Exists) {
  $Rootfs = Join-Path $Work "rootfs.tar.gz"
  if (-not (Test-Path -LiteralPath $Rootfs)) {
    Write-Host "downloading base image..."
    Invoke-Native "curl.exe" @("-fL", $ImageUrl, "-o", $Rootfs)
    Assert-Native "base image download"
  }
  Write-Host "importing distro $Distro into $InstallDir..."
  Invoke-Native "wsl.exe" @("--import", $Distro, $InstallDir, $Rootfs, "--version", "2")
  Assert-Native "wsl --import $Distro"
}

# Disk bounds (spec requirement 4): sparse form so freed blocks return to
# the host, and the size cap where the installed WSL supports it. Both are
# guarded: an unsupported verb warns and the keeper's floor guard remains
# the operative bound.
Invoke-Native "wsl.exe" @("--manage", $Distro, "--set-sparse", "true")
if ($LASTEXITCODE -ne 0) {
  Write-Host "note: --set-sparse unsupported on this WSL; keeper floor guard carries the bound"
}
Invoke-Native "wsl.exe" @("--manage", $Distro, "--resize", $VhdCap)
if ($LASTEXITCODE -ne 0) {
  Write-Host "note: --resize unsupported on this WSL; cap stands as the import default, floor guard carries the bound"
}

# Optional mesh join key: a venue-secrets.env beside this script may carry
# TS_AUTHKEY=<key>; without it the distro installs Tailscale unjoined and
# the join is the one line printed at the end.
$TsAuthKey = ""
$Secrets = Join-Path $Here "venue-secrets.env"
if (Test-Path -LiteralPath $Secrets) {
  $line = Get-Content -LiteralPath $Secrets |
    Where-Object { $_ -match '^TS_AUTHKEY=' } | Select-Object -First 1
  if ($line) { $TsAuthKey = $line -replace '^TS_AUTHKEY=', '' }
}

Write-Host "running in-distro setup..."
Invoke-Native "wsl.exe" @("-d", $Distro, "-u", "root", "--exec", "mkdir", "-p", "/tmp/venue-setup")
Assert-Native "staging dir"
# Payload staged from the distro folder (this script's parent), copied byte-exact through the
# host mount by wsl.exe: no shell on either side re-encodes it.
foreach ($f in @("setup-in-distro.sh")) {
  $src = ConvertTo-WslPath (Join-Path (Split-Path $Here -Parent) $f)
  Invoke-Native "wsl.exe" @("-d", $Distro, "-u", "root", "--exec", "cp", $src, "/tmp/venue-setup/$f")
  Assert-Native "staging $f"
}
$pubSrc = ConvertTo-WslPath $VenuePub
Invoke-Native "wsl.exe" @("-d", $Distro, "-u", "root", "--exec", "cp", $pubSrc, "/tmp/venue.pub")
Assert-Native "staging venue.pub"
Invoke-Native "wsl.exe" @("-d", $Distro, "-u", "root", "--exec", "env", "TS_AUTHKEY=$TsAuthKey", "bash", "/tmp/venue-setup/setup-in-distro.sh", "/tmp/venue.pub")
Assert-Native "in-distro setup"
Invoke-Native "wsl.exe" @("--terminate", $Distro)

Write-Host ""
Write-Host "bootstrap complete. Bring the venue up with:  powershell -File `"$Here\venue-up.ps1`""
if (-not $TsAuthKey) {
  Write-Host "Tailscale is installed but unjoined. One-time join, inside the distro:"
  Write-Host "  wsl -d $Distro -u root -- tailscale up --hostname $($env:COMPUTERNAME.ToLower())-venue"
}
