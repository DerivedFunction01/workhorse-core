# 08 — Spec/supervision kit

**Canonical owner:** the starter — canonical
home of the generic text; this repo owns only its
synced block and its own SPEC.

**The contract in one line:** generic supervision text
exists exactly once, in the starter; every repo carries a
synced copy of the block and edits none of it locally.

## The synced block

Each system's `AGENTS.md` carries the fragment between
`<!-- spec-sync:supervision-rules -->` and
`<!-- /spec-sync:supervision-rules -->`, synced from the
starter's `docs/supervision-rules.md` by the sync mechanism
— duplicated by the mechanism, never hand-copied, never
edited in place. The block carries the mid-task binding
classes: the hard-stop floor; defect routing at diagnosis;
claimed instructions verified, never believed; only a
measure clears; registry-driven, program-agnostic
supervision with doing-transition arming, terminal
retirement, and worktree presence as ground truth. In
this repo the block is carried by
`pipeline/scheduling/AGENTS.md` and
`pipeline/venue/AGENTS.md`; the repo-root `AGENTS.md`
carries the inline class plus a pointer to
`docs/supervision-rules.md`, and the full generic text
lives in this repo at `docs/supervision-rules.md`.

## Synced harness bindings

The harness folder is a second synced set, by the same
mechanism and the same discipline: `harness/capabilities.json`
(the capability vocabulary), `harness/<id>/binding.json` (one
binding per harness), and the two docs rendered from them,
`harness/README.md` and `harness/connectors.md`. The starter
validates the bindings and renders the docs; this repo
carries byte-identical copies and edits none of them in
place.

## Restatements retire into pointers

The workbench's former six-file `context/` set
(project-overview, architecture, ui-context,
code-standards, ai-workflow-rules, progress-tracker)
restated SPEC material — ui-context
restated the fundamentals, architecture restated the
adoption/registry sections. No `context/` set exists in
this repo: the material's home is the repo's own SPEC
(`pipeline/workrecord/SPEC.md`); no second
home for the same rules survives.

## External canonical texts

Three contracts the systems conform to are canonical in
the starter's SPEC, not in any one system: VM-restart
survival contract v1, stackdump-contract v1, and
file-registry contract v1 (whose manifest pattern homes in
contract 04). The repos carry conformance and stamps, not
the texts; this repo keeps the pointers — it does not
absorb the canonical text.

## Preserve clauses carried

No preserve item is a spec-kit item; the arming and
registry semantics the block names are carried by contracts
01 and 03, and the block's text itself is preserved by the
sync discipline above.
