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
