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

## The stop

Two recorded levels, one record (var/lease-stop.json,
sync/lease/lifecycle/lease_stop.py): halt - no extensions
and no successor generations, standing sessions living
out their caps - and kill - standing Colab leases
released through the endings machinery. The record is
written by whichever surface the owner reaches; the
actuation surface is bin/venue-lease-stop, and a chat
word is the always-available writer of it. Every minting
path reads the record before it mints - the acquire
creation branch, the renewal attempt, the extension path
- so a stop issued through any one surface binds every
minter, and it survives any node's death because it is
read from the shared store, not carried by a node. Under
a standing stop the duty election never seats a node:
the VM holds the duty, its own mint sites gated by the
same record. The kill side carries the owner's
asymmetry: killing broadcasts freely - the kill act
itself and every reaper pass while the stop stands -
duplicates harmless because release is idempotent, while
minting stays singleton under the election and
stop-gated, because a double mint is the harm. Resume is
the owner's word recorded the same way (the record is
removed), and the standing state reads back on the same
surfaces (venue-lease-stop show). A stop issued in an
away window takes full effect with no further presence:
the record is the whole act, and every pass that reads
it is already running.

Enablement, not election, seats the kit. The computed
election form stood for a day and was replaced on the
owner's refinement, deleted rather than kept beside its
successor: the kit is planted on every node, and
enablement is a recorded state (var/kit-enablement.json,
sync/runner/kit_enablement.py) - default off, enabled for
exactly one node by the owner's manual act, carried in
an epoch. The kit's act path fences on the epoch and on
a fresh arbiter confirmation (bin/venue-kit-takeover, on
the family cadence, delivers the current holder's grant
into its node's var): a takeover increments the epoch,
the arbiter never re-confirms a fenced holder, and a
returning former holder's grant goes stale inside the
confirmation bound and stands down. Takeover grounds on
positive evidence only - the holder's daemon stamps
stopping as it goes down (and clears the stamp at
startup), the stamp standing past its bound with a fresh
standby next in priority is the whole case, and silence
or a failed route grounds nothing, the VM form carrying
the duty meanwhile. An owner-disabled node never
auto-enables; disabling the holder vacates the duty
until the owner enables another. The lease stop binds
above enablement on every node.

The chain refinement (the owner's form, after the pay
monitor's forward chain in the same estate): the
candidates stand as one ordered chain in the config
(kit_enablement.chain), local nodes first in the owner's
stated order, and the VM as the chain's floor - the
VM-batched form always exists, so the chain never
bottoms out into no kit anywhere. Enablement sits at the
highest standing node and rolls down the chain on the
holder's loss; failback is the monitor's own walk from
the top, so a higher node standing fresh again resumes
the seat at the next arbiter pass. What transferred from
the monitor's form: the ordered candidate chain walked
from the top at every pass; standing decided on the
node's own functional evidence, never on a process's
mere presence (the monitor's canary probe is the analog
of the node's self-stamped heartbeat); adoption over
restart - a holder whose grant stands current is
confirmed, not re-seated; and the roll as automatic
machinery end to end, its outcome named in the pass's
own record. What did not transfer, with its reason: the
monitor decides a node is out on a failed functional
probe - negative evidence - while the kit's roll-down
requires the holder's positive stopping stamp, because
the harm asymmetry runs the other way (a forward rolled
on a false negative costs a re-dial; a kit rolled on one
risks the double mint); and the monitor's chain has no
floor - all candidates down is a held forward - while
the kit's chain floors at the VM form, because the
arbiter itself is a standing executor of the duty. The
epoch fence applies at every roll, failback included.
