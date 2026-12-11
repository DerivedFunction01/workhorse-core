#!/usr/bin/env bash
# Composed command for the venue-runner-transient-restore entry:
# the job's two duties, in order, exactly as its cron body
# prescribes. The server captures output; the entry's report rule
# (on_failure + verify-failed fail pattern + release report
# patterns) decides what reaches the main thread.
#
# Paths are derived from this script's own location (portability
# rule: no hardcoded home/workspace paths in tracked files):
# WS_ROOT is the workspace root, overridable via SCHEDULER_WORKSPACE.
set -uo pipefail

. "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/paths.sh"
export PATH="$SCHED_PATH"

# Argument surface: none. The empty declaration is
# parsed by the unified argv contract's bash adapter
# (contract home: pipeline/platform/argv.py; adapter:
# argv.sh in the same home, resolved from this script's
# own location): any argument is a usage refusal
# (exit 2); --help prints the generated usage.
. "$SCHED_OPS_DIR/../../platform/argv.sh"
argv_tool colab_transient_restore.sh "Composed command for the venue-runner-transient-restore entry."
argv_parse "$@" || exit 2
[ "$ARGV_HELP" = 1 ] && exit 0

REPO_ROOT="$SCHED_REPO_ROOT"
WS_ROOT="${SCHEDULER_WORKSPACE:-$SCHED_WS_ROOT}"

python3 "$REPO_ROOT/../venue/ops/mirror_transient.py" restore
restore_rc=$?
if [[ $restore_rc -ne 0 ]]; then
  exit $restore_rc
fi

python3 "$REPO_ROOT/../venue/bin/venue-lease" reap
exit $?
