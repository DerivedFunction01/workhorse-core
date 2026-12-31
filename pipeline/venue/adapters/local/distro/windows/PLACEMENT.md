# Control-plane placement: Windows side

The venue distro's control plane lives and executes on the Windows
side of the host. The distro carries the workload side only: sshd, the
Tailscale client as the distro's own mesh node, the job toolset,
/workspace/runs, and the venue job slice. No recovery act depends on
the distro being alive to run it: every control-plane act is issued
from PowerShell against wsl.exe, from the Windows-side checkout of this
repo, so a distro that cannot boot leaves its recovery intact beside
it.

| Component | Current home | New home | Verification act |
| --- | --- | --- | --- |
| Bootstrap | bootstrap-host.sh, run in Git Bash from a checkout standing in the WSL filesystem | bootstrap-host.ps1 in this folder, Windows-side checkout, PowerShell; it also writes both WSL idle timeouts disabled into the host .wslconfig, merged with standing settings | Full run from PowerShell in the Windows checkout: import, disk bounds, setup, terminate, each step observed; .wslconfig read back with instanceIdleTimeout and vmIdleTimeout at -1 |
| Reinstall | VENUE_REINSTALL=1 on bootstrap-host.sh | $env:VENUE_REINSTALL = "1" on bootstrap-host.ps1 | Reinstall run from PowerShell against the standing distro: unregister, disk cleanup, fresh import, setup, terminate, each step observed |
| Venue-up | venue-up.sh, Git Bash | venue-up.ps1, PowerShell, boot and door polls issued to wsl.exe | Run with the distro stopped: the venue reports up with its mesh address |
| Manual hard reset | host-reset.sh, Git Bash | host-reset.ps1: wsl.exe --terminate plus venue-up.ps1, entirely from Windows | Run from PowerShell against the live venue: terminate observed, venue reports up after |
| Keeper | keeper.sh driven from the Windows checkout by the venue-keeper Scheduled Task through wsl.exe (a WSL-resident invocation is refused) | keeper.ps1 in this folder, registered as the Scheduled Task venue-keeper every five minutes by its -Install switch, the one name the standing task already carries | Task registered under the one name and a pass run by hand from PowerShell: stamp written, door state read through wsl.exe |
| Keeper health stamp and reset state | /workspace/keeper inside the distro | The Windows-side control folder (default: the control folder under the install dir, $env:VENUE_CONTROL_DIR overrides) | Stamp and reset-state files read back from the control folder after a keeper pass |
| Automatic hard reset | keeper.sh from the Windows side: wsl.exe --terminate plus venue-up after three bad passes, once an hour at most | keeper.ps1: wsl.exe --terminate plus venue-up.ps1 after three consecutive bad passes, once an hour at most | Forced bad passes against a stopped door service: the reset fires on the third pass and does not repeat inside the hour |
| Setup-in-distro staging | bootstrap-host.sh stages setup-in-distro.sh and keeper.sh into the distro-side staging folder through wsl.exe from WSL bash | bootstrap-host.ps1 stages setup-in-distro.sh and venue.pub through wsl.exe from PowerShell; keeper.sh is not staged, the keeper stands on the Windows side | Bootstrap run: the staged files read back inside the distro before setup executes |

## Non-literal mappings

Two acts in the bash forms have no literal equivalent outside the
distro. Each carries a named replacement, not a silent drop.

- Single-service restart: the keeper restarts a dead ssh or
  tailscaled service singly from outside, through wsl.exe as root
  (systemctl restart). The act carries over literally; keeper.ps1
  issues it as its dead-service answer, and the whole-distro form,
  terminate plus venue-up.ps1, stands only as the hard-reset
  escalation after three bad passes.
- Freed-block reclaim: the in-distro keeper runs fstrim, which has no
  outside equivalent. The sparse virtual disk set at bootstrap
  (--set-sparse) returns freed blocks to the host as the standing
  mechanism. The residual compact is a named manual act outside the
  keeper cadence: wsl --shutdown, then Optimize-VHD against the
  distro's virtual disk, run by an administrator.

## Superseded portion

setup-in-distro.sh still installs the in-distro keeper: the
/usr/local/bin/venue-keeper install, the venue-keeper.service and
venue-keeper.timer units, and their enablement. That portion is
superseded by keeper.ps1. The landing act strips it from
setup-in-distro.sh; until the strip lands, bootstrap-host.ps1 stages
no keeper.sh, by design, and delete-wsl-residence.ps1 removes the
installed remains from a standing distro.

## Headline verification

The placement stands proven when both acts are observed from the
Windows side:

- A manual reset and a keeper pass, each executed from PowerShell in
  the Windows checkout with the distro stopped, bring the venue up.
- The reinstall form, executed from PowerShell with the distro
  unregistered, completes the import and setup and leaves the venue
  ready for venue-up.ps1.

delete-wsl-residence.ps1 is the one-time act that clears the old
residence: run once from PowerShell, it terminates the distro, removes
the in-distro checkout, the staging dir, the in-distro keeper and its
units, and the in-distro keeper state, and verifies each target absent
with the workload side untouched. On the standing distro the act has
already executed from the Windows side; a run there verifies each
target absent and changes nothing.
