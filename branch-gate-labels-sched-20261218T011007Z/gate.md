# Hardware-labels union gate (scheduling package)

TREE_SHA 8a0c166cd4f0f5e5d3fa6302a19575226013e215
CHECK_EXIT 1
CHECK_REPROOF 1
VERDICT RED

## check leg tail
```
import-isolation: ok (169 files scanned)
import-isolation: repo population 9 packages, 1014 files scanned

##### repo (scanner runners)
repo-scanners: 0 scanner runner(s) discovered

##### repo (register-required)
== repo register-required (tracked register match + write-surface ignore coverage)
register-required: 25 tracked files on the registered surface
  registered and tracked: 25
  system-owned job: card-watch.yaml
  system-owned job: colab-store-prune.yaml
  system-owned job: decision-actuate.yaml
  system-owned job: file-registry-check.yaml
  system-owned job: flap-watch.yaml
  system-owned job: foreign-census.yaml
  system-owned job: formation-clone-sweep.yaml
  system-owned job: gap-actuate.yaml
  system-owned job: gap-overview.yaml
  system-owned job: load-monitor.yaml
  system-owned job: local-test-watch.yaml
  system-owned job: restart-reconcile.yaml
  system-owned job: stale-mockup-cleanup.yaml
  system-owned job: storage-watch.yaml
  system-owned job: venue-cli-guard.yaml
  system-owned job: venue-extend-guard.yaml
  system-owned job: venue-runner-transient-restore.yaml
  system-owned job: venue-state-actuate.yaml
  system-owned job: venue-state-sampler.yaml
  system-owned job: venue-trim-hourly.yaml
  system-owned job: vm-restart-detector.yaml
  system-owned job: workbench-viewer-doctor.yaml
  system-owned job: worktree-trim-deep.yaml
  system-owned job: worktree-trim-hourly.yaml
  write surface covered: pipeline/scheduling/state
  write surface covered: pipeline/scheduling/bodies
  write surface covered: pipeline/scheduling/jobs-overlay
  write surface covered: pipeline/scheduling/staging
  write surface covered: pipeline/venue/results/landings
  write surface covered: pipeline/venue/var
  write surface covered: pipeline/platform/var
  write surface covered: pipeline/platform/state
  write surface covered: pipeline/attention/var

== gate summary
scheduling       RED
repo-census      green
repo-linecap     green
repo-portability green
repo-writeruniqueness green
repo-argvidioms  green
repo-fixturehome green
repo-fixturebudget green
repo-jobregistry green
repo-foreigncensus RED
repo-importisolation green
repo-scanners    green
repo-registerrequired green
check: RED — scheduling, repo-foreigncensus
=== pipeline/scheduling exit 1 ===
```
