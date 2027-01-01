# The offload form

Standing venue work runs on the venue machines. The code
and scripts for a venue's standing passes are planted on
the machine and run by the machine's own daemon
scheduling; the Muse VM authors, dispatches, and reads
records. It does not execute a venue's standing work, and
load that belongs to a venue is a scheduling defect when
it lands on the VM.

## The form

- A standing pass lives on its node: its code, its state,
  and its cadence are the node's own (a systemd daemon,
  state in the node's venue tree, restarts by the node's
  service manager). The node's networking is native -
  tailnet addresses are dialed directly, and no proxy,
  pin, or borrowed credential stands in the pass's world.
- The VM's part is authoring and evidence: it writes the
  code, plants it on the node, fires one-off jobs, and
  reads the records the node writes. Visibility is by
  reading the node's records, never by the node pushing
  into the agent, and never by a VM-side process standing
  in for the pass.
- Bindings are declared per node, in the node's own
  venue config: a node whose process classes are never
  write-denied binds the writer locally; the VM binds its
  server-mediated writer for its own classes. Machinery
  that exists only because of the VM's process classes -
  proxy pins and door shims, hook-carried cadences,
  deferral faces for classes that cannot dial - is the
  VM's own apparatus and does not plant onto a node.
- One-off work follows the same direction at fire time:
  a job's execution mass runs on the venue it targets,
  and the VM's share of a fire is the dispatch and the
  record, priced accordingly.

## Adoption

A leg moves to its node by spike, per leg, against five
criteria: daemon form on the node; native reach with no
proxy environment; rotation survival - cycles advancing
across this VM's credential rotations with zero
agent-class touches; scripted restart recovery with
state intact; record visibility from this VM. A leg that
passes proceeds to implementation on the same evidence;
a leg that fails stays on its incumbent form with the
falsification on the record.

## Multiple nodes

Kit carriage is per-node identical: every local venue is
planted with the same daemon and legs, and each node's
legs are its own node's - the sampler samples itself, its
liveness prices its own record, its guard extends its own
deadline. No leg of the kit is fleet-singleton, so a
second plant differs from the first only in its config
entry; the plant itself is the scripted form, repeated.

The fleet-singleton duties - the Colab rotation, reaping,
actuation - are a separate set, carried by election, not
by plant. The config declares the candidates in priority
order (duty_election). Each node's daemon stamps a
heartbeat into its var every cycle; the mirror carries it
beside the liveness face. The holder is a pure function
of the mirrored heartbeats (sync/runner/duty_election):
the first candidate in priority order whose heartbeat is
fresh at the freshness bound holds the duty; with no
candidate fresh, the VM holds it - the arbiter that owns
the records the duties act on - so the duty has a holder
in every combination: both nodes standing, either alone,
or neither. Exactly-once is by construction: every reader
computes the same holder from the same faces, and the
duties arbitrate on the records they advance, never on
an executor's memory. A holder that dies mid-duty leaves
the record it was advancing standing as the record reads;
its heartbeat goes stale at the bound, the next reader
elects the next candidate (or the VM), and the duty
resumes from the record - the gap is bounded by the
freshness bound plus one read, minutes against lease
deadlines measured in hours.
