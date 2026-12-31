# verify-keeper.ps1 - the keeper verification acts from
# PLACEMENT.md, driven as one script from the Windows-side
# checkout's windows folder (the folder this file is copied
# into, beside keeper.ps1). Run by hand in PowerShell:
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\verify-keeper.ps1
# Acts: (1) a keeper pass by hand - health stamp written to
# the control folder, door state in it read back; (2) the
# door state cross-read through wsl.exe against the stamp;
# (3) the headline act - distro terminated, host-reset.ps1
# brings the venue up, a second pass stamps again. Prints a
# verdict line per act and writes the same lines to the
# control folder as keeper-verify-<stamp>.log. Exit code is
# the number of failed acts. Changes nothing persistent:
# the -Install registration is a separate, later act.

$ErrorActionPreference = "Continue"
$Here = $PSScriptRoot
$Distro = if ($env:VENUE_DISTRO) { $env:VENUE_DISTRO } else { "venue-ubuntu" }
$InstallDir = if ($env:VENUE_INSTALL_DIR) { $env:VENUE_INSTALL_DIR } else { Join-Path $env:USERPROFILE "venue-distro" }
$ControlDir = if ($env:VENUE_CONTROL_DIR) { $env:VENUE_CONTROL_DIR } else { Join-Path $InstallDir "control" }
$StampPath = Join-Path $ControlDir "health.json"
# Named apart from the $stamp objects the acts read: PowerShell
# variables are case-insensitive, and a $stamp assignment would
# silently replace this path for every later read.
$Pwsh = (Get-Process -Id $PID).Path
$script:Failed = 0
$script:Log = @()

function Record($name, $ok, $detail) {
  $verdict = if ($ok) { "PASS" } else { "FAIL"; $script:Failed += 1 }
  $line = "keeper-verify ${name}: $verdict - $detail"
  $script:Log += $line
  Write-Host $line
}

function Read-Stamp {
  # A read racing the keeper's stamp write can come back
  # locked or empty; retry inside the read so a transient
  # never surfaces as an absent or empty stamp.
  for ($i = 0; $i -lt 5; $i++) {
    try {
      $raw = [System.IO.File]::ReadAllText($StampPath)
      if ($raw.Trim() -ne "") { return $raw | ConvertFrom-Json }
    } catch { }
    Start-Sleep -Milliseconds 400
  }
  return $null
}

function Get-StampTime {
  param($StampObj)
  $parsed = [DateTime]::MinValue
  if ($null -ne $StampObj -and [DateTime]::TryParse($StampObj.stamped_at, [ref]$parsed)) {
    return $parsed.ToUniversalTime()
  }
  return $null
}

function Invoke-KeeperPass {
  & $Pwsh -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Here "keeper.ps1") | Out-Null
  return $LASTEXITCODE
}

# Act 0: the host .wslconfig carries both idle timeouts off.
$cfgText = ""
$cfgPath = Join-Path $env:USERPROFILE ".wslconfig"
if (Test-Path -LiteralPath $cfgPath) { $cfgText = Get-Content -LiteralPath $cfgPath -Raw }
Record "wslconfig-idle-timeouts" ($cfgText -match "instanceIdleTimeout\s*=\s*-1" -and $cfgText -match "vmIdleTimeout\s*=\s*-1") `
  "read back from $cfgPath"

# Act 1: a pass by hand on the standing venue (the bootstrap
# leaves the distro terminated; venue-up settles it first, so
# the pass measures the keeper, not a cold boot). The stamp is
# judged by its own stamped_at against the pass start.
& $Pwsh -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Here "venue-up.ps1") | Out-Null
$passStart = (Get-Date).ToUniversalTime().AddSeconds(-5)
$rc = Invoke-KeeperPass
$stamp = Read-Stamp
$stampedAt = Get-StampTime $stamp
$fresh = ($null -ne $stampedAt) -and ($stampedAt -ge $passStart)
Record "hand-pass" ($rc -eq 0 -and $null -ne $stamp -and $fresh) `
  "exit=$rc stamped_at=$($stamp.stamped_at) ssh=$($stamp.ssh) tailscaled=$($stamp.tailscaled) host_free_gb=$($stamp.host_free_gb) vhdx_gb=$($stamp.vhdx_gb) floor_ok=$($stamp.floor_ok)"

# Act 2: door state cross-read through wsl.exe.
$lines = (& wsl.exe -d $Distro --exec systemctl is-active ssh tailscaled 2>$null) |
  ForEach-Object { "$_".Trim() }
$door = "$($lines[0]) $($lines[1])"
Record "door-cross-read" ($null -ne $stamp -and $door -eq "$($stamp.ssh) $($stamp.tailscaled)") `
  "wsl reads '$door', stamp reads '$($stamp.ssh) $($stamp.tailscaled)'"

# Act 3: headline - terminate, host-reset brings the venue up.
& wsl.exe --terminate $Distro 2>$null | Out-Null
Start-Sleep -Seconds 3
$resetOut = & $Pwsh -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Here "host-reset.ps1") 2>&1 | Out-String
$resetRc = $LASTEXITCODE
$up = ($resetOut -match "venue up:") -and ($resetOut -match "ip=\S+")
Record "headline-reset" ($resetRc -eq 0 -and $up) `
  "exit=$resetRc $($resetOut.Trim().Split([Environment]::NewLine)[-1])"

$passStart2 = (Get-Date).ToUniversalTime().AddSeconds(-5)
$rc2 = Invoke-KeeperPass
$stamp2 = $null
$deadline2 = (Get-Date).AddSeconds(60)
while ($true) {
  $stamp2 = Read-Stamp
  $t2 = Get-StampTime $stamp2
  if ($null -ne $t2 -and $t2 -ge $passStart2 -and
      -not [string]::IsNullOrEmpty($stamp2.ssh) -and
      -not [string]::IsNullOrEmpty($stamp2.tailscaled)) { break }
  if ((Get-Date) -ge $deadline2) { break }
  Start-Sleep -Seconds 3
}
Record "pass-after-reset" ($rc2 -eq 0 -and $null -ne $stamp2 -and $stamp2.ssh -eq "active" -and $stamp2.tailscaled -eq "active") `
  "exit=$rc2 stamped_at=$($stamp2.stamped_at) ssh=$($stamp2.ssh) tailscaled=$($stamp2.tailscaled)"

$logName = "keeper-verify-" + (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ") + ".log"
New-Item -ItemType Directory -Force -Path $ControlDir | Out-Null
Set-Content -LiteralPath (Join-Path $ControlDir $logName) -Encoding Ascii -Value ($script:Log -join [Environment]::NewLine)
Write-Host "keeper-verify: $($script:Failed) failed act(s); log at $ControlDir\$logName"
exit $script:Failed
