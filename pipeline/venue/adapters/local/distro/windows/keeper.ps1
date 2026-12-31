# keeper.ps1 - the Windows-side venue keeper (spec requirements 4 and
# 6). Replaces the in-distro keeper.sh: the keeper's duties are acts on
# the distro, so they live outside it, and a distro that cannot boot
# cannot take its own recovery down with it. Runs from a Scheduled Task
# every five minutes (register it once with: keeper.ps1 -Install).
# Three duties: watch the services the venue door stands on and answer
# a dead one from outside; guard the host drive floor (read natively
# from Windows, the real host figure) and stamp the state in the
# Windows-side control folder, where the measures read it; and escalate
# to a hard reset when a door service stays down across passes.
#
# The dead-service answer is a single-service restart from outside,
# issued through wsl.exe as root; terminate the distro and bring it
# up again with venue-up.ps1 is reserved for the hard-reset
# escalation below, never the first answer. Freed-block reclaim
# likewise has no outside form:
# the sparse virtual disk (set at bootstrap) returns freed blocks, and
# the residual compact is a named manual act outside this cadence (see
# PLACEMENT.md).
param([switch]$Install)

# A pass that cannot write its stamp or read its door has
# failed: errors terminate, never ride through to a clean exit.
# Native acts are judged by exit code alone (a door probe's
# non-zero exit is its answer, not an error).
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false

$Distro = if ($env:VENUE_DISTRO) { $env:VENUE_DISTRO } else { "venue-ubuntu" }
$FloorGB = if ($env:VENUE_HOST_FLOOR_GB) { [int]$env:VENUE_HOST_FLOOR_GB } else { 15 }
$InstallDir = if ($env:VENUE_INSTALL_DIR) { $env:VENUE_INSTALL_DIR } else { Join-Path $env:USERPROFILE "venue-distro" }
$ControlDir = if ($env:VENUE_CONTROL_DIR) { $env:VENUE_CONTROL_DIR } else { Join-Path $InstallDir "control" }
$Here = $PSScriptRoot
$TaskName = if ($env:VENUE_KEEPER_TASK) { $env:VENUE_KEEPER_TASK } else { "venue-keeper" }

if ($Install) {
  $Pwsh = (Get-Process -Id $PID).Path
  $action = New-ScheduledTaskAction -Execute $Pwsh `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$Here\keeper.ps1`""
  $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes 5) `
    -RepetitionDuration (New-TimeSpan -Days 3650)
  $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive -RunLevel Limited
  $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
  Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
    -Principal $principal -Settings $settings -Force | Out-Null
  Write-Host "keeper installed: scheduled task '$TaskName' runs keeper.ps1 every 5 minutes"
  return
}

New-Item -ItemType Directory -Force -Path $ControlDir | Out-Null
$Stamp = Join-Path $ControlDir "health.json"
$ResetState = Join-Path $ControlDir "reset-state"
$Pwsh = (Get-Process -Id $PID).Path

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

function Get-DoorState {
  # A distro still booting answers with blanks or nothing; poll
  # until systemctl returns both states or the bound expires, so
  # a pass never stamps an empty door state off a fresh boot.
  $deadline = (Get-Date).AddSeconds(30)
  $lines = @()
  while ($true) {
    $lines = @((Invoke-Native "wsl.exe" @("-d", $Distro, "--exec", "systemctl", "is-active", "ssh", "tailscaled") -Capture) |
      ForEach-Object { "$_".Trim() } | Where-Object { $_ -ne "" })
    if ($lines.Count -ge 2) { return @($lines[0], $lines[1]) }
    if ((Get-Date) -ge $deadline) { break }
    Start-Sleep -Seconds 3
  }
  $ssh = if ($lines.Count -ge 1) { $lines[0] } else { "unknown" }
  $ts  = if ($lines.Count -ge 2) { $lines[1] } else { "unknown" }
  return @($ssh, $ts)
}

function Invoke-VenueUp {
  # venue-up.ps1 ends with an exit code; run it as a child PowerShell
  # process so the keeper pass continues to its stamp.
  Invoke-Native $Pwsh @("-NoProfile", "-File", (Join-Path $Here "venue-up.ps1"))
  return ($LASTEXITCODE -eq 0)
}

function Write-Atomic {
  param([string]$Path, [string]$Content)
  $tmp = "$Path.tmp"
  Set-Content -LiteralPath $tmp -Encoding Ascii -Value $Content
  # Replace, never delete-then-move: a reader of the stamp
  # always sees the whole old file or the whole new one.
  if (Test-Path -LiteralPath $Path) {
    # The host runtime (.NET Framework, PowerShell 5.1) wants
    # a real backup path for Replace; the sibling is removed
    # as soon as the replace lands.
    $backup = "$Path.bak"
    [System.IO.File]::Replace($tmp, $Path, $backup)
    Remove-Item -LiteralPath $backup -Force
  } else {
    Move-Item -LiteralPath $tmp -Destination $Path
  }
  # The replace carries the staging file's times; restamp the
  # destination so its write time is this pass's own moment.
  (Get-Item -LiteralPath $Path).LastWriteTimeUtc = [DateTime]::UtcNow
}

function Restart-DoorService {
  param([string]$Service)
  Invoke-Native "wsl.exe" @("-d", $Distro, "-u", "root", "--exec", "systemctl", "restart", $Service)
}

# Door watch: probe through wsl.exe (the probe itself boots a stopped
# distro), and restart each dead service singly from outside.
$sshState, $tsState = Get-DoorState
if ($sshState -ne "active") { Restart-DoorService "ssh" }
if ($tsState -ne "active") { Restart-DoorService "tailscaled" }
if ($sshState -ne "active" -or $tsState -ne "active") {
  $sshState, $tsState = Get-DoorState
}

# Host floor, read natively: Get-PSDrive reports the host drive itself,
# never a guest-side mount's estimate of it.
$drive = Get-PSDrive -Name C -ErrorAction SilentlyContinue
$hostFreeGB = if ($drive) { [math]::Floor($drive.Free / 1GB) } else { $null }
$floorOk = $true
if ($null -ne $hostFreeGB -and $hostFreeGB -lt $FloorGB) { $floorOk = $false }

# Disk figure, read from the host side: the disk image's actual size
# on the host drive. A guest-side free-space read reports the virtual
# disk's apparent size, not real space on the host.
$vhdxGB = $null
$vhdx = Join-Path $InstallDir "ext4.vhdx"
if (Test-Path -LiteralPath $vhdx) {
  $vhdxGB = [int64][math]::Floor((Get-Item -LiteralPath $vhdx).Length / 1000000000)
}

# Bad-pass accounting: a door service still down at stamp time, after
# the outside answer above, counts a bad pass. Three bad passes in a
# row escalate to the automatic hard reset below.
$bad = 0
$lastReset = 0
if (Test-Path -LiteralPath $ResetState) {
  $parts = (Get-Content -LiteralPath $ResetState -TotalCount 1) -split '\s+'
  if ($parts.Count -ge 1 -and $parts[0] -match '^\d+$') { $bad = [int]$parts[0] }
  if ($parts.Count -ge 2 -and $parts[1] -match '^\d+$') { $lastReset = [int64]$parts[1] }
}
if ($sshState -eq "active" -and $tsState -eq "active") { $bad = 0 } else { $bad += 1 }
Write-Atomic -Path $ResetState -Content "$bad $lastReset"

$now = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
$hostJson = if ($null -eq $hostFreeGB) { "null" } else { "$hostFreeGB" }
$vhdxJson = if ($null -eq $vhdxGB) { "null" } else { "$vhdxGB" }
$floorJson = if ($floorOk) { "true" } else { "false" }
$stampJson = "{`"stamped_at`":`"$now`",`"host_free_gb`":$hostJson,`"vhdx_gb`":$vhdxJson,`"floor_gb`":$FloorGB,`"floor_ok`":$floorJson,`"ssh`":`"$sshState`",`"tailscaled`":`"$tsState`"}"
Write-Atomic -Path $Stamp -Content $stampJson

# Automatic hard reset, the outside form: terminate plus venue-up.ps1,
# at most once an hour so a fault that survives the reset cannot loop
# it.
$nowEpoch = [int64]([DateTimeOffset]::UtcNow.ToUnixTimeSeconds())
if ($bad -ge 3 -and ($nowEpoch - $lastReset) -ge 3600) {
  Write-Atomic -Path $ResetState -Content "0 $nowEpoch"
  Invoke-Native "wsl.exe" @("--terminate", $Distro)
  [void](Invoke-VenueUp)
}
