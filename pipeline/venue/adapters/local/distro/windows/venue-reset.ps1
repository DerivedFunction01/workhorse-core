# venue-reset.ps1 - the manual hard reset of the local venue: a full
# power cut of the distro and a clean start, for the wedge no service
# restart cures. The PowerShell form of venue-reset.sh, run entirely
# from Windows: the terminate is issued to wsl.exe here, and the start
# is venue-up.ps1 beside this script. The keeper carries the automatic
# form (it terminates and restarts the distro itself when a door
# service stays down across its passes); this script is the by-hand
# form.
$Distro = if ($env:VENUE_DISTRO) { $env:VENUE_DISTRO } else { "venue-ubuntu" }
$Here = $PSScriptRoot

Write-Host "hard reset: terminating distro $Distro..."
& wsl.exe --terminate $Distro 2>$null | Out-Null
Start-Sleep -Seconds 2
# venue-up.ps1 ends with an exit code; run it as a child PowerShell
# process so its code lands here instead of ending this process early.
$Pwsh = (Get-Process -Id $PID).Path
& $Pwsh -NoProfile -File (Join-Path $Here "venue-up.ps1")
exit $LASTEXITCODE
