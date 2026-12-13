#!/usr/bin/env python3
"""The birth face: a fresh record's claiming launcher, and
the launch-lost verdict that reads it.

Every fresh record is born at one seam (records.
claim_first_save), and the claim stamps the record's birth
face: birth_pid, the claiming process's own pid, and
birth_form, the form the record was claimed under — the
claim site's declaration (claims.pre_claim's daemonize,
local_birth's local, colab_envelope's envelope) or the
default, foreground, for the attached dispatch's claim.
save_record never rewrites the stamps: a resume's plain
save keeps the birth the record was claimed with, which
is the daemon-child adoption form — the adopted record's
birth face is its parent's claim, and its driver stamp
(daemon_child_pid) is what its own verdicts read.

The stamps exist because the forms were not equally
decidable when their launcher died. A daemonized fire was
always decidable: its claim carries the deadline and the
child pid, and claims.claim_lost / daemon_orphan settle
it from those alone. A foreground fire carried nothing —
no pid, no form, no deadline — so a launcher killed after
the claim but before any launch stamp landed left a
record indistinguishable from a machinery freeze, and
the only verdict that could reach it was the
stale-starting clock: a two-hour time proxy over launcher
stamps, behind a venue session read. The specimen
: three foreground fires of one job, killed
by the scheduler ops route's killpg during a minutes-long
pre-acquire stretch after a restart, froze at "starting"
with no evidence on the record that anything had died.

launch_lost is the birth face's verdict, and it is pid
evidence alone, no clock: a starting record whose birth
form is not the daemonize form, carrying no daemon child
stamp and no launch_at / launch_confirmed_at — the
launch never began — whose birth pid is provably dead
is lost NOW, at any record age. A live birth pid is
never lost, at any age either: the pre-acquire stretch
that killed the specimens is legitimately minutes long,
and a launcher inside it is healthy exactly as long as
it lives.

A session stamp is NOT launch evidence, and this
verdict does not read it. Session assignment precedes
the launch on every leg — the Colab acquire stamps it
before the window opens; the local birth literal
carries it from the record's first save — so its
presence says where a launch would land, never that
one began. The specimen that proved the point
(the bake-off fire): the session was warm,
the kill landed after assignment but inside the
window's first upload, and the record wore its session
stamp at "starting" with no launch stamps — under a
session exclusion it was unreachable here and fell to
the two-hour clock, while the sampler read the healthy
session's standing run directory as the run's own
wedged tree. What excludes a record is a launch stamp,
not an assignment.

The boundaries are the neighbouring classes': a record
with any launch stamp is past this verdict — its truth
is the reconciles' and the stale-starting clock's; a
daemonize-form record is claims' classes' alone (its
birth pid is the parent's, dead by design the moment
the child spawns), as is any record carrying a daemon
child stamp. A shard set's parent is excluded on its
shard_run_ids stamp — born at the seam in "starting"
but not a launch: its claiming process exits at
submission by design, and the set, not the submitter,
drives its state. A pre-change record, carrying no
birth stamps, never settles here — the time proxy
remains its only verdict, as before.

One further boundary, on the same principle as the
daemon child stamp: the birth pid must name the
record's CURRENT driver, and it does so only for the
incarnation that claimed the record. A resume re-drive
(dispatch's and local_resume's, in the same form)
re-stamps the record "starting" with resumed_at and
keeps the original birth pid, while the driver becomes
the resume process — a pid the birth face does not
carry (a daemonized resume re-stamps daemon_child_pid
instead, and is excluded on that stamp). A record
carrying resumed_at is therefore outside this verdict:
its incarnation's truth is the stale-starting clock's,
which reads resumed_at as a launcher stamp, and a
resume that itself dies pre-launch settles there,
exactly as it did before this verdict existed.

The local legs land inside the same boundary, each on
its own driver semantics. A local fresh birth's
claiming process IS its launch driver: the dispatch
runs its surrogate staging, its prelaunch / transport
window, and its launch step in-process (local_birth's
counterpart close names those legs as the dispatch's
own), so its death mid-window strands the record
exactly as a Colab foreground death does — the local
starting settle already concludes launch-lost for that
shape, on its clock behind an adapter read; the birth
face concludes it on pid evidence in one collector
pass. A local daemonized birth adopts the daemonize
pre-claim and is excluded with its form; a local resume
carries resumed_at and is excluded with every resume.
"""

import json

from .claims import pid_alive
from .driver_face import driver_face, settle_licensed, withhold_settle
from .foundation import RUNS
from .records import checkpoint_terminal_face, is_shard_parent, mark_terminal, settle_from_terminal_face


def launch_lost(rec: dict) -> bool:
    """True exactly when the record's birth face decides
    it lost: "starting", the launch never began (no
    launch_at, no launch_confirmed_at — a session stamp
    is assignment, not a launch, and does not exclude),
    the claiming incarnation still driving (no
    resumed_at: a resume keeps the birth pid while
    another process drives), a non-daemonize birth form
    declared, no daemon child stamp riding the record,
    and the birth pid provably dead. Any missing stamp
    is undecidable, never lost — a malformed pid is not
    a dead one."""
    if rec.get("state") != "starting":
        return False
    if is_shard_parent(rec):
        return False
    if rec.get("launch_at") or rec.get("launch_confirmed_at"):
        return False
    if rec.get("resumed_at"):
        return False
    form = rec.get("birth_form")
    if not form or form == "daemonize":
        return False
    if rec.get("daemon_child_pid") is not None:
        return False
    pid = rec.get("birth_pid")
    if not isinstance(pid, int) or pid <= 0:
        return False
    return not pid_alive(pid)


def settle_launch_lost(rec: dict, terminal_state=None) -> dict:
    """The birth-lost settle, the daemon-orphan settle's
    twin: the driver face is read first (driver_face —
    the birth pid is the face's driver stamp where no
    daemon child stands), and only a face that positively
    reads death licenses the settle — the record then
    terminalizes failed / launch-lost naming its dead
    birth launcher and its form, and the finding names
    the re-drive. A face reading alive (the launcher's
    own window writing stands fresh — a pid reading from
    a table that cannot see the launcher is contradicted
    by the record itself) or unread withholds the settle:
    the record stands, its face stamped."""
    # The venue-side terminal face first (consolidation
    # C1, the shared records read): a supplied fresh
    # reader state carrying a checkpoint terminal
    # verdict settles the record on that verdict — the
    # launcher-dead settle below never reads over a
    # venue-side completion.
    if terminal_state is not None:
        term_face = checkpoint_terminal_face(terminal_state)
        if term_face is not None and settle_from_terminal_face(rec, term_face):
            return {"run_id": rec["run_id"], "job": rec.get("job"), "action": f"settled {term_face['state']} from the venue-side checkpoint terminal face (exit {term_face['exit_code']}): the record face read launch-dead over a venue-side terminal run"}
    face = driver_face(rec)
    if not settle_licensed(face):
        return withhold_settle(rec, face, "birth-lost")
    mark_terminal(rec, "failed", launch_lost=True, error=f"record still 'starting' with its birth launcher (pid {rec.get('birth_pid')}, form '{rec.get('birth_form')}') dead and no launch begun: the launcher died after claiming the record, before the launch landed; relaunch with --resume {rec['run_id']} to retry")
    return {"run_id": rec["run_id"], "job": rec.get("job"), "action": "marked failed (launch-lost): birth-lost 'starting' record whose birth launcher died pre-launch; relaunch with --resume RUN_ID"}


def settle_launch_losts() -> list[dict]:
    """The birth-lost closing pass over the record store,
    claims.settle_daemon_orphans' sibling: every
    "starting" record the birth face decides as lost
    terminalizes through settle_launch_lost, on the
    record's own stamps alone — no venue read, no clock —
    so it rides the standing collector beside the
    daemon-orphan pass and closes the foreground records
    no census branch reaches promptly (a fire whose
    launcher died in pre-acquire, on a venue whose census
    cadence is the only other reader). A record whose
    driver face withholds its settle is not a finding
    here, on the daemon-orphan pass's terms: the face is
    stamped on its record by the withheld settle, and
    this list names terminaled records only. Per-record
    non-raising: one bad record never stops the pass."""
    findings = []
    if not RUNS.exists():
        return findings
    for f in sorted(RUNS.glob("*.json")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if rec.get("state") != "starting":
            continue
        try:
            if launch_lost(rec):
                finding = settle_launch_lost(rec)
                if not finding.get("withheld"):
                    findings.append(finding)
        except Exception:  # noqa: BLE001 — per-record isolation
            continue
    return findings
