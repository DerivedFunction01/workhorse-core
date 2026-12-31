# delete-wsl-residence.ps1 - the one-time removal of the control
# plane's residence inside the venue distro. Run once from PowerShell
# on the host, after keeper.ps1 is installed on the Windows side. The
# distro is terminated, the in-distro control-plane remains are removed
# as root through wsl.exe, and the distro is left terminated.
#
# Removed: the in-distro workhorse-core checkout (the control plane's
# working copy inside the thing it controls), the bootstrap staging dir
# /tmp/venue-setup, the in-distro keeper /usr/local/bin/venue-keeper
# and its venue-keeper.service / venue-keeper.timer units, and the
# keeper state under /workspace/keeper.
#
# Untouched, by name: the workload side. sshd and its config, the
# Tailscale client and the distro's mesh identity, the job toolset,
# /workspace/runs, and the venue job slice all stay exactly as they
# stand. Idempotent: an absent target is reported and skipped.
$ErrorActionPreference = "Stop"
# Native acts are judged by exit code alone: a wsl.exe warning
# on stderr is not a failure of the act.
$PSNativeCommandUseErrorActionPreference = $false
$Distro = if ($env:VENUE_DISTRO) { $env:VENUE_DISTRO } else { "venue-ubuntu" }
$VenueUser = if ($env:VENUE_USER) { $env:VENUE_USER } else { "agent" }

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

Write-Host "terminating distro $Distro..."
Invoke-Native "wsl.exe" @("--terminate", $Distro)

# The removal runs as one root shell inside the distro (the wsl.exe
# call boots it again; the final terminate below leaves it down). The
# keeper timer is disabled first so no in-distro keeper pass can
# rewrite its state while the state is being removed.
$cleanup = @'
set -u
systemctl disable --now venue-keeper.timer venue-keeper.service >/dev/null 2>&1 || true
systemctl daemon-reload >/dev/null 2>&1 || true
for target in \
  "CHECKOUTS" \
  /tmp/venue-setup \
  /usr/local/bin/venue-keeper \
  /etc/systemd/system/venue-keeper.service \
  /etc/systemd/system/venue-keeper.timer \
  /workspace/keeper
do
  if [ "$target" = "CHECKOUTS" ]; then
    for checkout in \
      "/home/VENUE_USER/workhorse-core" \
      /root/workhorse-core \
      /workspace/workhorse-core
    do
      if [ -e "$checkout" ]; then
        rm -rf -- "$checkout"
        echo "removed: $checkout"
      else
        echo "absent:  $checkout"
      fi
    done
  elif [ -e "$target" ]; then
    rm -rf -- "$target"
    echo "removed: $target"
  else
    echo "absent:  $target"
  fi
done
'@
$cleanup = $cleanup -replace 'VENUE_USER', $VenueUser

Invoke-Native "wsl.exe" @("-d", $Distro, "-u", "root", "--exec", "bash", "-c", $cleanup)
if ($LASTEXITCODE -ne 0) { throw "in-distro removal failed with exit code $LASTEXITCODE" }

# Verification read: every target must read absent.
$verify = @'
missing=0
for target in \
  "/home/VENUE_USER/workhorse-core" \
  /root/workhorse-core \
  /workspace/workhorse-core \
  /tmp/venue-setup \
  /usr/local/bin/venue-keeper \
  /etc/systemd/system/venue-keeper.service \
  /etc/systemd/system/venue-keeper.timer \
  /workspace/keeper
do
  if [ -e "$target" ]; then
    echo "STILL PRESENT: $target"
    missing=1
  fi
done
exit $missing
'@
$verify = $verify -replace 'VENUE_USER', $VenueUser
Invoke-Native "wsl.exe" @("-d", $Distro, "-u", "root", "--exec", "bash", "-c", $verify)
$verifyExit = $LASTEXITCODE

Invoke-Native "wsl.exe" @("--terminate", $Distro)
if ($verifyExit -ne 0) {
  throw "verification failed: a control-plane target is still present in $Distro"
}
Write-Host "WSL residence removed: no control-plane target remains in $Distro; the workload side is untouched and the distro is terminated."
