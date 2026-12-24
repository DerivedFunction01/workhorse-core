#!/usr/bin/env python3
"""The venue adapter contract: one interface in the runner
core; each venue kind implements transport + reads only.

This module is the contract's definition — shapes,
vocabularies, capability declarations, and the protocol
surface. It carries no behavior: no adapter lives here,
no consumer is rewired here. The adapters (W2 Colab, W3
local) implement the surface over their existing legs;
the core consumers (sweep, attach, collector — W5) are
rewritten against it at fan-in.

The contract's rules, binding on every implementation:

- Unknown is never a verdict. A read that fails, times
  out, or cannot resolve its target returns the "unknown"
  member of its vocabulary; no consumer may treat an
  unknown as presence, absence, life, or death. (The
  local tri-state reader's rule, generalized: a lost
  read is never a verdict.)
- mark_terminal stays the only terminal write. Adapters
  return readings and verdicts; they never move a run
  record to a terminal state. Terminal transitions are
  the core's, through records.mark_terminal — the one
  write that saves the record and emits its exactly-one
  run-terminal event.
- The probe has one verdict vocabulary for both kinds,
  and route-blocked is distinct from busy: a probe whose
  channel is blocked by the venue's own access state
  (a first-access approval outstanding, an egress wall)
  reports "route-blocked", never "busy". An implementation
  consults the venue's liveness/approval state before
  collapsing a timeout into a verdict — a timeout alone
  cannot distinguish a loaded kernel from a blocked
  route (the ember-ridge-94 specimen, where an approval
  blockage read as a busy kernel for two fires).
- Confirmation policy is declared, not improvised: an
  adapter's capability flags state how many agreeing
  reads a terminal-grade verdict stands on
  (confirmation_reads). A contested read serves no
  verdict, whatever the adapter.
- Record birth is the core's: claim-first-save, and
  detached_launch stamped on both kinds. An adapter's
  launch returns a receipt; it does not stamp the
  record's launch bookkeeping.
- Collection accounting is the core's: declared-vs-pulled,
  freshness, contention, and hold are computed from the
  adapter's stats, never inside the adapter. Freshness
  attribution uses a per-run discriminator beyond the
  root mtime wherever the adapter can supply one
  (OutputStat.discriminator).
- Ending semantics are declared per adapter behind the
  one release verb: "record-only" (release ends the
  registration; the venue itself stands) or
  "stop-runtime" (release stops the runtime). No
  consumer branches on the kind to learn this.
"""

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

# The one probe verdict vocabulary. "ok" the channel
# answered; "busy" the channel carried the request and
# the kernel is executing (a timeout that the venue's
# liveness state corroborates as load); "failed" the
# channel itself refused or errored; "route-blocked"
# the request never reached the venue — its own access
# state (approval outstanding, egress) stopped it;
# "unknown" the probe itself could not be carried out.
PROBE_VERDICTS = ("ok", "busy", "failed", "route-blocked", "unknown")

# read_run kinds, the local reader's tri-state plus its
# exit form: "exit" carries the terminal evidence,
# "running" carries fresh evidence of life, "absent" is
# a readable pass finding no run, "unknown" is no read.
READING_KINDS = ("exit", "running", "absent", "unknown", "dead")

# confirm_launch footprints: "footprint" the launch
# landed (job pids, an exit stamp, a log tail, or a
# checkpoint — the launch confirmation's own test),
# "absent" a readable pass with no footprint at all,
# "unknown" the pass itself could not be read.
FOOTPRINT_VERDICTS = ("footprint", "absent", "unknown")

# venue_alive verdicts: "present" the venue stands in
# its census, "absent-confirmed" absence confirmed
# across the standing confirmation window, "unknown"
# the census itself could not be read.
ALIVENESS_VERDICTS = ("present", "absent-confirmed", "unknown")

# Declared ending semantics behind the one release verb.
ENDING_SEMANTICS = ("record-only", "stop-runtime")

# Declared resume forms: "flag" the kind's entry carries
# a --resume that relaunches a run id under the claims
# discipline; "none" the kind has no resume form.
RESUME_FORMS = ("flag", "none")

# Declared stop forms: how an adapter's stop_run act
# ends a run's venue-side execution. "tree-term" — the
# run's process tree is terminated in its venue (the
# local container's per-run tree). "session-stop" — the
# run's session runtime is stopped: the session is the
# smallest process handle the Colab kind exposes.
# "none" — the kind declares no stop act.
STOP_FORMS = ("tree-term", "session-stop", "none")


@dataclass(frozen=True)
class ProbeResult:
    """One probe of a venue target's channel. The field
    shape is today's bind_probe dict exactly — {"live",
    "result", "detail"} — so records stamped with a probe
    (rec["bind_probe"]) carry the same face whichever
    kind probed. live is the binding bit: ok and busy
    bind (the channel answered, or is provably executing);
    failed, route-blocked, and unknown do not."""

    live: bool
    result: str
    detail: str = ""

    def __post_init__(self):
        if self.result not in PROBE_VERDICTS:
            raise ValueError(f"probe result {self.result!r} not in {PROBE_VERDICTS}")

    def as_dict(self) -> dict:
        return {"live": self.live, "result": self.result, "detail": self.detail}

    @classmethod
    def from_dict(cls, data: dict) -> "ProbeResult":
        return cls(live=bool(data.get("live")), result=data.get("result", "unknown"),
                   detail=data.get("detail", "") or "")


@dataclass(frozen=True)
class RunReading:
    """One read of a run's venue-side truth. kind "exit"
    carries exit_code (the verdict's evidence — a codeless
    exit is not an exit reading, it is "unknown"),
    finished_at (the run's own completion stamp, never
    the reader's), and output_tail. kind "running" carries
    evidence_at, the freshest evidence stamp the read
    observed. "absent" and "unknown" carry nothing: an
    absent reading is a readable pass, an unknown is no
    read at all. kind "dead" (local form): the run's
    container stands with no exit file and its root
    process is gone — the run cannot progress, and the
    reading is a readable pass like "absent", never a
    lost read."""

    kind: str
    exit_code: int | None = None
    finished_at: str | None = None
    output_tail: str = ""
    evidence_at: str | None = None

    def __post_init__(self):
        if self.kind not in READING_KINDS:
            raise ValueError(f"reading kind {self.kind!r} not in {READING_KINDS}")
        if self.kind == "exit" and self.exit_code is None:
            raise ValueError("an exit reading carries its exit code; a codeless exit is unknown")

    def as_dict(self) -> dict:
        """The local reader's dict shape ({"reading", ...}),
        so existing consumers of read_run_state read a
        contract reading unchanged."""
        out = {"reading": self.kind}
        if self.kind == "exit":
            out.update(exit_code=self.exit_code, finished_at=self.finished_at,
                       output_tail=self.output_tail)
        if self.evidence_at is not None:
            out["evidence_at"] = self.evidence_at
        return out

    @classmethod
    def from_dict(cls, data: dict) -> "RunReading":
        kind = data.get("reading", "unknown")
        if kind == "exit":
            return cls(kind=kind, exit_code=data.get("exit_code"),
                       finished_at=data.get("finished_at"),
                       output_tail=data.get("output_tail", "") or "",
                       evidence_at=data.get("evidence_at"))
        return cls(kind=kind, evidence_at=data.get("evidence_at"))


@dataclass(frozen=True)
class LaunchReceipt:
    """What an adapter's launch hands back: the run's
    identity on the venue. The core owns the record's
    launch bookkeeping (claim, stamps, state); the
    receipt is evidence, not a record face."""

    run_id: str
    session: str | None = None
    remote_out: str | None = None
    detail: str = ""


@dataclass(frozen=True)
class OutputStat:
    """One declared output's venue-side stat. size and
    mtime are the freshness inputs; discriminator is the
    per-run attribution evidence beyond the root mtime
    (a run-id-bearing path, a content hash, a generation
    stamp) where the adapter can supply one, else None —
    the core's contention accounting reads its absence
    as the weaker attribution, never as a match."""

    name: str
    size: int
    mtime: float
    discriminator: str | None = None


@dataclass(frozen=True)
class FetchReceipt:
    """A fetch's verified receipt: what landed, how many
    bytes, and the hash the landing was verified against
    (per-part verification is the standing transfer rule
    on the kinds that chunk; a fetch that cannot verify
    says so in verified=False rather than implying it)."""

    path: str
    dest: str
    bytes: int
    sha256: str | None = None
    verified: bool = False


@dataclass(frozen=True)
class PutReceipt:
    """A put_file's verified receipt: the remote path,
    the bytes sent, and the read-back hash. A put is
    complete only on a verified read-back — the receipt
    is the proof, on both kinds."""

    remote_path: str
    bytes: int
    sha256: str | None = None
    verified: bool = False


@dataclass(frozen=True)
class ExecResult:
    """One bounded exec's outcome. returncode is None
    when the exec never returned one (timeout, channel
    failure) — timed_out and detail say which."""

    returncode: int | None
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    detail: str = ""


@dataclass(frozen=True)
class AdapterCapabilities:
    """The per-adapter declarations the core branches on
    — declared here, never inferred from the venue kind
    at a consumer.

    - collect_is_noop: the kind has no collection leg;
      finalize is its read verdict alone (today's local).
    - confirmation_reads: how many agreeing reads a
      terminal-grade verdict stands on (local exit
      verdicts: two; a contested read serves no verdict).
    - ending_semantics: what the one release verb does
      on this kind — ENDING_SEMANTICS.
    - resume_form: the kind's re-drive form — RESUME_FORMS.
    - stop_form: how the adapter's stop_run act ends a
      run's venue-side execution — STOP_FORMS.
    """

    collect_is_noop: bool
    confirmation_reads: int
    ending_semantics: str
    resume_form: str
    stop_form: str = "none"

    def __post_init__(self):
        if self.ending_semantics not in ENDING_SEMANTICS:
            raise ValueError(f"ending semantics {self.ending_semantics!r} not in {ENDING_SEMANTICS}")
        if self.resume_form not in RESUME_FORMS:
            raise ValueError(f"resume form {self.resume_form!r} not in {RESUME_FORMS}")
        if self.stop_form not in STOP_FORMS:
            raise ValueError(f"stop form {self.stop_form!r} not in {STOP_FORMS}")
        if self.confirmation_reads < 1:
            raise ValueError("confirmation_reads is a count of agreeing reads, at least one")


@runtime_checkable
class VenueAdapter(Protocol):
    """The adapter surface. One implementation per venue
    kind; transport + reads only — every method returns
    contract shapes and writes nothing to the record
    store. Targets and records are the core's dicts,
    passed through; the adapter reads from them only the
    fields its transport needs (session, remote_out,
    run_id, target)."""

    name: str
    capabilities: AdapterCapabilities

    def probe(self, target) -> ProbeResult:
        """Prove the target's channel answers, in the one
        verdict vocabulary — consulting the venue's
        liveness/approval state before any timeout is
        collapsed into a verdict."""
        ...

    def read_run(self, rec: dict) -> RunReading:
        """One read of the run's venue-side truth."""
        ...

    def launch(self, rec: dict, script, uploads) -> LaunchReceipt:
        """Place the run on the venue and start it. The
        record's birth and launch stamps are the core's;
        the adapter returns the receipt."""
        ...

    def confirm_launch(self, rec: dict) -> str:
        """One reader pass over the run's launch venue:
        a FOOTPRINT_VERDICTS member."""
        ...

    def stat_outputs(self, remote_out: str, names) -> dict:
        """Stat the declared outputs in the run's out
        dir: {name: OutputStat | None} — None is a
        readable absence, never a failed stat."""
        ...

    def stat_root(self, names) -> dict:
        """Stat the named outputs at the venue's root
        (the misplaced-output surface): {name:
        OutputStat | None}, same absence rule."""
        ...

    def fetch(self, path: str, dest) -> FetchReceipt:
        """Move one venue file to dest, verified."""
        ...

    def venue_alive(self, rec: dict) -> str:
        """The venue's census verdict for the run's
        session: an ALIVENESS_VERDICTS member. Absence
        is confirmed across the standing window by the
        core's absence clock; the adapter serves the
        census read, the core owns the confirmation."""
        ...

    def ensure_reachable(self, target) -> ProbeResult:
        """Bring the target's transport up if the kind
        has one to bring (a forwarder, a tunnel) and
        prove it with the one probe vocabulary."""
        ...

    def exec(self, target, script: str, timeout: float | None = None) -> ExecResult:
        """One bounded exec on the venue. Long work is
        launched detached and read back, never held open
        on the channel."""
        ...

    def put_file(self, target, local_path, remote_path: str) -> PutReceipt:
        """Place one file on the venue, complete only on
        a verified read-back."""
        ...

    def stop_run(self, rec: dict, target=None) -> dict:
        """End the run's venue-side execution and return
        the verdict {"stopped": bool, "form": the
        adapter's stop_form, "detail": str}. stopped
        stands only on the kind's own post-stop read: an
        act whose effect could not be read back is not a
        stop. The record is untouched — the core settles
        it from the verdict."""
        ...


class BaseVenueAdapter:
    """The protocol as a base: an adapter subclasses,
    sets name + capabilities, and overrides the surface.
    Every method refuses NotImplementedError — a partial
    adapter fails loudly at its first unimplemented leg
    rather than silently half-serving a consumer."""

    name: str = ""
    capabilities: AdapterCapabilities

    def probe(self, target) -> ProbeResult:
        raise NotImplementedError

    def read_run(self, rec: dict) -> RunReading:
        raise NotImplementedError

    def launch(self, rec: dict, script, uploads) -> LaunchReceipt:
        raise NotImplementedError

    def confirm_launch(self, rec: dict) -> str:
        raise NotImplementedError

    def stat_outputs(self, remote_out: str, names) -> dict:
        raise NotImplementedError

    def stat_root(self, names) -> dict:
        raise NotImplementedError

    def fetch(self, path: str, dest) -> FetchReceipt:
        raise NotImplementedError

    def venue_alive(self, rec: dict) -> str:
        raise NotImplementedError

    def ensure_reachable(self, target) -> ProbeResult:
        raise NotImplementedError

    def exec(self, target, script: str, timeout: float | None = None) -> ExecResult:
        raise NotImplementedError

    def put_file(self, target, local_path, remote_path: str) -> PutReceipt:
        raise NotImplementedError

    def stop_run(self, rec: dict, target=None) -> dict:
        raise NotImplementedError
