#!/usr/bin/env python3
"""The venue adapter contract: one interface in the runner
core; each venue kind implements transport + reads only.
This module is the contract's definition — shapes,
vocabularies, capability declarations, and the protocol
"""

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

# The one probe verdict vocabulary. "ok" the channel
# answered; "busy" the channel carried the request and
# the kernel is executing (a timeout that the venue's
PROBE_VERDICTS = ("ok", "busy", "failed", "route-blocked", "unknown")

# read_run kinds, the local reader's tri-state plus its
# exit form: "exit" carries the terminal evidence,
# "running" carries fresh evidence of life, "absent" is
READING_KINDS = ("exit", "running", "absent", "unknown", "dead")

# confirm_launch footprints: "footprint" the launch
# landed (job pids, an exit stamp, a log tail, or a
# checkpoint — the launch confirmation's own test),
FOOTPRINT_VERDICTS = ("footprint", "absent", "unknown")

# venue_alive verdicts: "present" the venue stands in
# its census, "absent-confirmed" absence confirmed
# across the standing confirmation window, "unknown"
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
STOP_FORMS = ("tree-term", "session-stop", "none")


@dataclass(frozen=True)
class ProbeResult:
    """One probe of a venue target's channel. The field
    shape is today's bind_probe dict exactly — {"live",
    "result", "detail"} — so records stamped with a probe
    """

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
    """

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
    """

    run_id: str
    session: str | None = None
    remote_out: str | None = None
    detail: str = ""


@dataclass(frozen=True)
class OutputStat:
    """One declared output's venue-side stat. size and
    mtime are the freshness inputs; discriminator is the
    per-run attribution evidence beyond the root mtime
    """

    name: str
    size: int
    mtime: float
    discriminator: str | None = None


@dataclass(frozen=True)
class FetchReceipt:
    """A fetch's verified receipt: what landed, how many
    bytes, and the hash the landing was verified against
    (per-part verification is the standing transfer rule
    """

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
    """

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
    """

    name: str
    capabilities: AdapterCapabilities

    def probe(self, target) -> ProbeResult:
        """Prove the target's channel answers, in the one
        verdict vocabulary — consulting the venue's
        liveness/approval state before any timeout is
        """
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
        """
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
        """
        ...


class BaseVenueAdapter:
    """The protocol as a base: an adapter subclasses,
    sets name + capabilities, and overrides the surface.
    Every method refuses NotImplementedError — a partial
    """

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
