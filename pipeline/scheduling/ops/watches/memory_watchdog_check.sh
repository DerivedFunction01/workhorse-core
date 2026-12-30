#!/usr/bin/env bash
# The scripted detection half of the memory-index-watchdog entry:
# compare ${HOME}/MEMORY.md (sha256 + byte size) against the
# baseline in ${WS}/memory-watch/baseline.sha256. The agent half
# (the cleanup under MAINTENANCE.md) lives in the entry's
# escalate_body and runs only when this check escalates.
#
# Exit codes: 0 = hash and size match the baseline (silence);
# 3 = mismatch (drift — escalate); 4 = baseline missing or
# unparseable (escalate distinctly); 5 = MEMORY.md missing or
# unreadable (escalate); 6 = topic-file threshold overage with
# the index matching (escalate to topic compaction — thresholds
# in MAINTENANCE.md: any one topic file over 40960 bytes, or
# the topic set over topic_file_count x 12800 bytes total (a
# per-topic register, so the set cap scales as topics are
# added); overridable via SCHEDULER_TOPIC_FILE_MAX_BYTES /
# SCHEDULER_TOPIC_PER_FILE_BYTES, with
# SCHEDULER_TOPIC_TOTAL_MAX_BYTES still overriding the
# computed set total outright);
# 7 = a topic file is missing its Locate: routing header with
# the index matching (rule 0a in MAINTENANCE.md — every topic
# file carries one Locate: line near its top).
# 8 = an unheld denylisted literal (the untracked platform
# denylist, same pattern as tools/portability_scan.py: env
# STARTER_DENYLIST_FILE or the platform's one home,
# pipeline/platform/state/denylist.txt; one literal per line,
# #-comments ignored) appears in a topic
# file, in ${HOME}/AGENTS.md, in MAINTENANCE.md, or in
# MEMORY.md itself, with the index matching (rule 0b in
# MAINTENANCE.md — those files carry
# no personal literals and no quoted speech). A hit line
# whose (file, line-content sha256) stands in the held
# register (${WS}/memory-watch/held-lines.tsv, maintained
# by cleanup passes under MAINTENANCE.md rule 3c) is held:
# it is not counted and never escalates. Findings report
# file + unheld line count only, never the literal itself.
# 9 = the denylist itself is absent or unreadable with the
# index matching (the check cannot run unprovisioned).
# 10 = a venue-status candidate stands in a living surface
# with the index matching (rule 0c in MAINTENANCE.md — a
# venue's up/down/usable face, its dialed address, and its
# liveness state are transient measurements that never
# stand as text in a living surface; the surfaces carry
# the pointer to the live measures and the read-fresh
# rule only). A candidate is a line naming a venue
# together with a status predicate in standing form, or a
# line carrying a dialed tailnet address as standing
# text; dated lines (specimen and measurement facts,
# whose home is the dated records) and lines carrying a
# pointer or correction marker are exempt. Findings
# report file + line count only, never the claim text.
# 11 = a conditional-register defect with the index
# matching (the two-class rule in MAINTENANCE.md: every
# entry in ${HOME}/memory/conditional.md carries, in its
# own text, the condition that ends it and the live source
# that verifies it, in Ends:/Verify: form; the register
# absent or unreadable is the same defect). Findings report
# the count only, never the entry text.
# 12 = a present-tense state pattern stands in MEMORY.md's
# Core section with the index matching (conditional state
# never stands in Core; named patterns only — an embargo,
# a stands-disabled/held face, an in-flight face, an
# until-fixed face — never prose judgment). Findings
# report the count only.
# A topic overage, missing header, or denylist finding riding
# on an index mismatch is appended to the exit-3 line instead.
# Non-zero exits are failures under the
# entry's ok_exit_codes [0], so each escalates with this script's
# one-line output attached.
#
# Paths are derived from this script's own location (portability
# rule: no hardcoded home/workspace paths in tracked files);
# SCHEDULER_MEMORY_FILE / SCHEDULER_BASELINE_FILE override.
set -uo pipefail

. "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/paths.sh"
export PATH="$SCHED_PATH"

# Argument surface: none. The empty declaration is
# parsed by the unified argv contract's bash adapter
# (contract home: pipeline/platform/argv.py; adapter:
# argv.sh in the same home, resolved from this script's
# own location): any argument is a usage refusal
# (exit 2); --help prints the generated usage. The
# refusal stands apart from this script's own verdict
# exits (0/3/4/5/6/7) documented above.
. "$SCHED_OPS_DIR/../../platform/argv.sh"
argv_tool memory_watchdog_check.sh "Memory watchdog check: one pass over the memory tree's health."
argv_parse "$@" || exit 2
[ "$ARGV_HELP" = 1 ] && exit 0
REPO_ROOT="$SCHED_REPO_ROOT"
WS_ROOT="${SCHEDULER_WORKSPACE:-$SCHED_WS_ROOT}"
USER_HOME_DIR="$SCHED_USER_HOME_DIR"

MEMORY_FILE="${SCHEDULER_MEMORY_FILE:-$USER_HOME_DIR/MEMORY.md}"
BASELINE_FILE="${SCHEDULER_BASELINE_FILE:-$WS_ROOT/memory-watch/baseline.sha256}"

if [[ ! -r "$BASELINE_FILE" ]]; then
  echo "MEMORY WATCHDOG: BASELINE MISSING - $BASELINE_FILE is absent or unreadable"
  exit 4
fi
base_hash="$(grep -E '^sha256:' "$BASELINE_FILE" | head -1 | sed 's/^sha256:[[:space:]]*//')"
base_bytes="$(grep -E '^bytes:' "$BASELINE_FILE" | head -1 | sed 's/^bytes:[[:space:]]*//')"
if [[ ! "$base_hash" =~ ^[0-9a-f]{64}$ || ! "$base_bytes" =~ ^[0-9]+$ ]]; then
  echo "MEMORY WATCHDOG: BASELINE MISSING - $BASELINE_FILE has no parseable sha256/bytes values"
  exit 4
fi
if [[ ! -r "$MEMORY_FILE" ]]; then
  echo "MEMORY WATCHDOG FAILURE - $MEMORY_FILE is missing or unreadable"
  exit 5
fi
cur_hash="$(sha256sum "$MEMORY_FILE" | cut -d' ' -f1)"
cur_bytes="$(stat -c %s "$MEMORY_FILE")"

TOPICS_DIR="${SCHEDULER_TOPICS_DIR:-$USER_HOME_DIR/memory/topics}"
TOPIC_FILE_MAX="${SCHEDULER_TOPIC_FILE_MAX_BYTES:-40960}"
# The set cap scales with the topic count: total limit =
# topic_file_count x this per-topic register (12800 x 12
# topics = the historical flat 153600). An explicit
# SCHEDULER_TOPIC_TOTAL_MAX_BYTES overrides the computed
# total outright.
TOPIC_PER_FILE="${SCHEDULER_TOPIC_PER_FILE_BYTES:-12800}"
TOPIC_TOTAL_OVERRIDE="${SCHEDULER_TOPIC_TOTAL_MAX_BYTES:-}"
topic_over=""
topic_missing_locate=""
topic_total=0
topic_count=0
if [[ -d "$TOPICS_DIR" ]]; then
  for f in "$TOPICS_DIR"/*.md; do
    [[ -e "$f" ]] || continue
    topic_count=$((topic_count + 1))
    sz="$(stat -c %s "$f")"
    topic_total=$((topic_total + sz))
    if (( sz > TOPIC_FILE_MAX )); then
      topic_over="${topic_over:+$topic_over; }$(basename "$f") is $sz bytes (limit $TOPIC_FILE_MAX)"
    fi
    if ! grep -q '^Locate:' "$f"; then
      topic_missing_locate="${topic_missing_locate:+$topic_missing_locate; }$(basename "$f") has no Locate: header"
    fi
  done
  if [[ -n "$TOPIC_TOTAL_OVERRIDE" ]]; then
    TOPIC_TOTAL_MAX="$TOPIC_TOTAL_OVERRIDE"
    topic_total_limit_desc="limit $TOPIC_TOTAL_MAX"
  else
    TOPIC_TOTAL_MAX=$((topic_count * TOPIC_PER_FILE))
    topic_total_limit_desc="limit $TOPIC_TOTAL_MAX = $topic_count topics x $TOPIC_PER_FILE per-topic"
  fi
  if (( topic_total > TOPIC_TOTAL_MAX )); then
    topic_over="${topic_over:+$topic_over; }topic set totals $topic_total bytes ($topic_total_limit_desc)"
  fi
fi

# The memory file sets are checked against the platform
# denylist only. Denylists are per-repo: the repo layer beside
# it (denylist.repo.txt) belongs to its own repo's portability
# scan and is never unioned into this check.
DENYLIST_FILE="${STARTER_DENYLIST_FILE:-$REPO_ROOT/../platform/state/denylist.txt}"
AGENTS_FILE="${SCHEDULER_AGENTS_FILE:-$USER_HOME_DIR/AGENTS.md}"
MAINTENANCE_FILE="$WS_ROOT/memory-watch/MAINTENANCE.md"
denylist_hits=""
denylist_missing=""
if [[ -r "$DENYLIST_FILE" ]]; then
  deny_tmp="$(mktemp)"
  grep -v '^[[:space:]]*#' "$DENYLIST_FILE" | grep -v '^[[:space:]]*$' > "$deny_tmp" || true
  if [[ -s "$deny_tmp" ]]; then
    deny_files=()
    if [[ -d "$TOPICS_DIR" ]]; then
      for f in "$TOPICS_DIR"/*.md; do
        [[ -e "$f" ]] && deny_files+=("$f")
      done
    fi
    [[ -r "$AGENTS_FILE" ]] && deny_files+=("$AGENTS_FILE")
    [[ -r "$MAINTENANCE_FILE" ]] && deny_files+=("$MAINTENANCE_FILE")
    [[ -r "$MEMORY_FILE" ]] && deny_files+=("$MEMORY_FILE")
    [[ -r "$USER_HOME_DIR/memory/conditional.md" ]] && deny_files+=("$USER_HOME_DIR/memory/conditional.md")
    # Held register: one row per held line, basename and the
    # sha256 of the line's exact content, tab-separated.
    # A hit line standing in the register is held under
    # MAINTENANCE.md rule 3c and never escalates; the
    # register absent reads as no holds.
    HELD_FILE="$WS_ROOT/memory-watch/held-lines.tsv"
    for f in "${deny_files[@]}"; do
      n=0
      while IFS= read -r ln; do
        [[ "$ln" =~ ^[0-9]+$ ]] || continue
        line="$(sed -n "${ln}p" "$f")"
        h="$(printf '%s' "$line" | sha256sum | cut -d' ' -f1)"
        if [[ -r "$HELD_FILE" ]] && grep -q -F -x "$(basename "$f")	$h" "$HELD_FILE"; then
          continue
        fi
        n=$((n + 1))
      done < <(grep -n -F -f "$deny_tmp" "$f" 2>/dev/null | cut -d: -f1)
      if (( n > 0 )); then
        denylist_hits="${denylist_hits:+$denylist_hits; }$(basename "$f") has $n unheld denylisted line(s)"
      fi
    done
  fi
  rm -f "$deny_tmp"
else
  denylist_missing="$DENYLIST_FILE is absent or unreadable"
fi

# Venue-status leg (rule 0c in MAINTENANCE.md): the living
# surfaces — the topic files, the index, AGENTS.md,
# TOOLS.md, and MAINTENANCE.md itself — carry no standing
# venue-status claim. TOOLS.md joins the file set for this
# leg only; it is not part of the denylist set above.
TOOLS_FILE="${SCHEDULER_TOOLS_FILE:-$USER_HOME_DIR/TOOLS.md}"
venue_status_hits=""
# The venue names this leg matches are never written in
# this script: a fleet target's name is instance data, not
# a tracked literal. The alternation starts from the
# generic forms (any local-<target> id, the leasable kind,
# the machine brand's short form) and gains every live
# target name resolved at run time from the untracked
# venue var — the lease files and the sampler's state
# files name the targets.
VENUE_VAR="${SCHEDULER_VENUE_VAR:-$(dirname "$SCHED_REPO_ROOT")/venue/var}"
venue_name_re='local-[a-z0-9-]+|Colab'
if [[ -d "$VENUE_VAR" ]]; then
  # Local faces only: the local lease files, and the
  # sampler state files whose names carry no trailing
  # numeric segment — ephemeral session generations all
  # carry one (or the kind name itself), standing local
  # machines do not, and session narrative is specimen
  # record, not this leg's class.
  for vf in "$VENUE_VAR"/lease-local-*.json "$VENUE_VAR"/venue-state-*.json; do
    [[ -e "$vf" ]] || continue
    t="$(basename "$vf" .json)"
    t="${t#lease-}"
    t="${t#venue-state-}"
    if [[ "$t" =~ -[0-9]+$ ]] || [[ "$t" == "colab" ]]; then
      continue
    fi
    [[ -n "$t" ]] || continue
    esc="$(printf '%s' "$t" | sed 's/\./\\./g')"
    case "|$venue_name_re|" in
      *"|$esc|"*) ;;
      *) venue_name_re="$venue_name_re|$esc" ;;
    esac
  done
fi
venue_pred_re='not usable|not-usable|unusable|unreachable|\bdown\b|\bdark\b|\bdead\b|\bgone\b|is up|is live|\bhealthy\b|\busable\b'
venue_addr_re='100\.(6[4-9]|[7-9][0-9]|1[0-1][0-9]|12[0-7])\.[0-9]{1,3}\.[0-9]{1,3}'
venue_exempt_re='[0-9]{4}-[0-9]{2}-[0-9]{2}|read fresh|route-check|stands struck|corrected|falsified|never been|engine-unreachable|at fire time|superseded|dead run|dead-stack|dead containers|gets down to|by ruling|sized down|settled|r[0-9]{9,}'
venue_files=()
if [[ -d "$TOPICS_DIR" ]]; then
  for f in "$TOPICS_DIR"/*.md; do
    [[ -e "$f" ]] && venue_files+=("$f")
  done
fi
[[ -r "$MEMORY_FILE" ]] && venue_files+=("$MEMORY_FILE")
[[ -r "$AGENTS_FILE" ]] && venue_files+=("$AGENTS_FILE")
[[ -r "$TOOLS_FILE" ]] && venue_files+=("$TOOLS_FILE")
[[ -r "$MAINTENANCE_FILE" ]] && venue_files+=("$MAINTENANCE_FILE")
for f in "${venue_files[@]}"; do
  n="$(grep -E "$venue_name_re" "$f" 2>/dev/null | grep -E -i "$venue_pred_re" | grep -v -E -i "$venue_exempt_re" | wc -l)"
  m="$(grep -E "$venue_addr_re" "$f" 2>/dev/null | grep -v -E -i "$venue_exempt_re" | wc -l)"
  c=$((n + m))
  if (( c > 0 )); then
    venue_status_hits="${venue_status_hits:+$venue_status_hits; }$(basename "$f") has $c venue-status candidate line(s)"
  fi
done

# Conditional-register leg (two-class rule in MAINTENANCE.md):
# every entry in the register carries Ends: and Verify: in
# its own text. An entry opens at a bullet line and runs to
# the next bullet or heading. The register absent or
# unreadable is the same defect class.
CONDITIONAL_FILE="${SCHEDULER_CONDITIONAL_FILE:-$USER_HOME_DIR/memory/conditional.md}"
conditional_hits=""
if [[ ! -r "$CONDITIONAL_FILE" ]]; then
  conditional_hits="conditional register $CONDITIONAL_FILE is absent or unreadable"
else
  cond_bad="$(awk '
    function flush() { if (inentry && !(seen ~ /Ends:/ && seen ~ /Verify:/)) bad++ }
    /^## / { flush(); inentry=0; seen=""; next }
    /^- / { flush(); inentry=1; seen=$0; next }
    { if (inentry) seen = seen " " $0 }
    END { flush(); print bad+0 }
  ' "$CONDITIONAL_FILE")"
  if [[ "${cond_bad:-0}" =~ ^[0-9]+$ ]] && (( cond_bad > 0 )); then
    conditional_hits="$(basename "$CONDITIONAL_FILE") has $cond_bad conditional entr(ies) naming no end condition or verifying source"
  fi
fi

# Core state-pattern leg (two-class rule): named present-tense
# state patterns never stand in MEMORY.md's Core section;
# conditional state lives in the register. Patterns only,
# never prose judgment.
core_state_hits=""
core_state_n="$(sed -n '/^## Core/,/^## Router/p' "$MEMORY_FILE" 2>/dev/null | grep -E -i -c 'embargo|stands disabled|stands held|in flight|until [^.]{0,60}fixed' || true)"
if [[ "${core_state_n:-0}" =~ ^[0-9]+$ ]] && (( core_state_n > 0 )); then
  core_state_hits="MEMORY.md Core has $core_state_n present-tense state line(s) (conditional state stands in the register, never in Core)"
fi

if [[ "$cur_hash" == "$base_hash" && "$cur_bytes" == "$base_bytes" ]]; then
  if [[ -n "$topic_over" ]]; then
    echo "TOPIC OVERAGE: $topic_over (index matches baseline)"
    if [[ -n "$topic_missing_locate" ]]; then
      echo "MISSING LOCATE HEADER: $topic_missing_locate"
    fi
    if [[ -n "$denylist_hits" ]]; then
      echo "DENYLIST HIT: $denylist_hits"
    fi
    if [[ -n "$denylist_missing" ]]; then
      echo "DENYLIST MISSING: $denylist_missing"
    fi
    exit 6
  fi
  if [[ -n "$topic_missing_locate" ]]; then
    echo "MISSING LOCATE HEADER: $topic_missing_locate (index matches baseline)"
    if [[ -n "$denylist_hits" ]]; then
      echo "DENYLIST HIT: $denylist_hits"
    fi
    if [[ -n "$denylist_missing" ]]; then
      echo "DENYLIST MISSING: $denylist_missing"
    fi
    exit 7
  fi
  if [[ -n "$denylist_hits" ]]; then
    echo "DENYLIST HIT: $denylist_hits (index matches baseline)"
    exit 8
  fi
  if [[ -n "$denylist_missing" ]]; then
    echo "DENYLIST MISSING: $denylist_missing (index matches baseline)"
    exit 9
  fi
  if [[ -n "$venue_status_hits" ]]; then
    echo "VENUE STATUS: $venue_status_hits (index matches baseline)"
    exit 10
  fi
  if [[ -n "$conditional_hits" ]]; then
    echo "CONDITIONAL DEFECT: $conditional_hits (index matches baseline)"
    exit 11
  fi
  if [[ -n "$core_state_hits" ]]; then
    echo "CORE STATE: $core_state_hits (index matches baseline)"
    exit 12
  fi
  echo "match: MEMORY.md equals the baseline (sha256 $cur_hash, $cur_bytes bytes); topic files within thresholds ($topic_total bytes total)"
  exit 0
fi
echo "MISMATCH: MEMORY.md sha256 $cur_hash ($cur_bytes bytes) vs baseline $base_hash ($base_bytes bytes)"
if [[ -n "$topic_over" ]]; then
  echo "TOPIC OVERAGE: $topic_over"
fi
if [[ -n "$topic_missing_locate" ]]; then
  echo "MISSING LOCATE HEADER: $topic_missing_locate"
fi
if [[ -n "$denylist_hits" ]]; then
  echo "DENYLIST HIT: $denylist_hits"
fi
if [[ -n "$denylist_missing" ]]; then
  echo "DENYLIST MISSING: $denylist_missing"
fi
if [[ -n "$venue_status_hits" ]]; then
  echo "VENUE STATUS: $venue_status_hits"
fi
if [[ -n "$conditional_hits" ]]; then
  echo "CONDITIONAL DEFECT: $conditional_hits"
fi
if [[ -n "$core_state_hits" ]]; then
  echo "CORE STATE: $core_state_hits"
fi
exit 3
