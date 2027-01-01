#!/usr/bin/env bash
# One restart pass: detect the boot, then reconcile what it
# orphaned. Both halves print their own lines; the pass
# carries the first non-zero exit (3 is both halves' speak
# class for an unreadable source, held in the entry's ok
# set; anything else is a hard failure).
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
rc=0
bash "$HERE/vm_boot_check.sh" || rc=$?
python3 "$HERE/restart_reconcile.py" || { rc2=$?; if [ "$rc" -eq 0 ]; then rc=$rc2; fi }
exit $rc
