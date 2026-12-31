# venue-up.ps1 - the one startup act for the local venue (spec
# requirement 6). The PowerShell form of venue-up.sh: run in PowerShell
# on the host. Starts the venue distro; systemd inside it starts sshd
# and the Tailscale client. Waits until the door answers, then prints
# the distro's mesh address. Idempotent: running it against a venue
# already up is a no-op that reports the address. The polls are reads
# issued to wsl.exe from Windows; nothing is restarted from here.
$Distro   = if ($env:VENUE_DISTRO)       { $env:VENUE_DISTRO }       else { "venue-ubuntu" }
$TimeoutS = if ($env:VENUE_UP_TIMEOUT_S) { [int]$env:VENUE_UP_TIMEOUT_S } else { 180 }

& wsl.exe -d $Distro --exec /bin/true 2>$null | Out-Null

$deadline = (Get-Date).AddSeconds($TimeoutS)
$state = ""
while ((Get-Date) -lt $deadline) {
  $lines = (& wsl.exe -d $Distro --exec systemctl is-active ssh tailscaled 2>$null) |
    ForEach-Object { "$_".Trim() }
  $state = ($lines -join " ")
  if ($state -eq "active active") {
    $ip = (& wsl.exe -d $Distro --exec tailscale ip -4 2>$null |
      Select-Object -First 1)
    if ($ip) { $ip = "$ip".Trim() } else { $ip = "unknown" }
    Write-Host "venue up: distro=$Distro ssh=active tailscale=active ip=$ip"
    exit 0
  }
  Start-Sleep -Seconds 5
}
Write-Error "venue NOT up after ${TimeoutS}s: distro=$Distro services='$state'"
exit 1
