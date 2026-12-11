# Workbench Viewer — SPEC

Status: **APPROVED** (the owner — the remaining
open questions resolved from the monitor repo's hard
lessons; see §13). The fundamentals (§11) are APPROVED
(with the owner's multi-theme + themes-folder
amendments) and wired in.

Provenance: this file is the SPEC of record
for the workbench harness as consolidated in this repo at
`pipeline/workrecord/`. It is ported from the standalone
workbench-viewer repo's `SPEC.md` — the sole copy after
that repo's retirement at the cutover —
recovered verbatim from its GitHub mirror
(the standalone repo's mirror, blob
`4c6dd403db4a807d38c3517a5d93febfaf708c16`). The port
keeps the approved text verbatim except for this header
and the two closing sections (§19, §20), which record
standing rulings that previously lived outside the SPEC.
Paths in the text name the harness's own layout; in this
repo the harness lives under `pipeline/workrecord/`
(`lib/`, `wb`, `templates/`, `ops/`), and its server feeds
are the Workbench app's read surface.

This is the viewer's own spec sheet. The viewer is a generic
harness for every project repo in this workspace; this spec
covers the harness alone. It is NOT tied to any adopting
project's spec: in particular, `example-project/SPEC.md`
specifies that project's pay-monitor application and dashboard
and says nothing about this harness, and this spec says
nothing about any project's application, data, or dashboard.
An adopting project's spec is that project's own durable
record — a mockup that lands in a project amends THAT
project's spec (see §9), never this one.

Sources this draft is drawn from (the owner's
rulings): the founding plan
(`2026-10-25-workbench-viewer-repo.md`),
the workbench data model in example-project subplan 09
Part B (inherited, generalized multi-project), this repo's
`context/architecture.md`, `context/project-overview.md`,
`README.md`, and the implementation as built (founding-plan
Steps 1–2 committed, Step 3 in progress at drafting time).
Where this spec and a context file disagree, the approved
version of this spec is normative for product behaviour and
the context file is updated to match.

## 0. Purpose and scope

A project accumulates scattered mockup artifacts, plan files,
and loose to-dos until nobody can say which mockup is
canonical, which plan is in flight, or what is blocked. The
Workbench Viewer fixes that by structure: one always-on
companion server reads every opt-in project's own data files
and serves ONE artifact whose per-project sections are
**Overview, Entries, Plans, Todos, Board**, and **Code**
(the Code facet is the consolidation of §21:
git state is a facet of the project, never a separate
destination).

Entries is one collection for every registry item,
whatever its kind (§4.1). Kind `artifact` names material
that is not a mockup but still awaits or records an owner
disposition — ruling explainers, decision sheets,
approval exhibits. The admittance test for that kind is
disposition alone: an item belongs iff it awaits or
records an owner ruling. Deliverables, outputs, and pure
reference documents are never registered — they are
project data, not disposition material. The collection
was two sibling sections (Mockups and Artifacts, split
at the feed by kind) until the unification
retired the boundary: the split's census was lopsided —
every registered entry was kind `artifact` and the
design-kind feeds served zero rows — and the two
surfaces had converged (one entry model, one stage, one
lifecycle). Kinds ride as labels now (§8.5).

Goals:

1. Any question of the form "which mockup is canonical,
   what's deferred, what's stale, what's a hard gate — in
   any project" is answerable from the viewer alone.
2. Adoption cost for a new repo is one tracked file
   (`workbench.yaml`) and zero code.
3. Mockup review happens in the viewer, with a comment log,
   so design feedback never travels as chat paste-back.
4. Plans read better in the viewer than as raw files:
   formatted, structured, with diagrams drawn.

In scope: the harness — `lib/`, the `wb` CLI, the companion
server, and the artifact — and the data contract it reads
from adopting projects.

Out of scope:

- Any project's application data: no pay figures, no project
  dashboards. The five sections are the boundary — the
  viewer renders work and design state, never project data.
  Repo browsing is the exception, absorbed from the git
  repo viewer (absorption plan,
  `2026-10-28-git-viewer-absorption`) and consolidated into
  the project's Code facet (§21): census,
  status, tree, peek, and guarded edit for every repo
  under the workspace root, manifest or not, reached
  through its project. A repo anchor (repo + path)
  legitimizes a peek and a diff against HEAD; arbitrary
  revision browsing stays out of scope.
- **another-project is registered (owner's ruling —
  reverses the earlier exclusion)** — it keeps its own maintenance
  system; the harness reads its data files only, as for any
  project; its adoption footprint is entirely untracked local
  files on its side.
- Scheduling: the harness emits job definitions
  (`wb print-schedule`); running them is a platform concern.
- Tracked goals: they stay in the Goals tab and are not
  mirrored onto the board.

## 1. Invariants

These hold for every component, every caller, and every
project. A change that breaks one is a defect, not a design
choice.

1. **One mutation path.** All registry and todo writes go
   through `lib/`. The `wb` CLI and the server call the same
   lib functions; the server contains **no SQL**. Hand-
   editing a project's `registry.db` or generated
   `registry.json` is a process violation.
2. **Ruled status, derived staleness.** A mockup's `status`
   changes only via a mutation carrying a ruling note.
   Staleness is computed at read time (age, days since
   verified, content drift), shown as a badge beside the
   status, and is never a status and never overwrites a
   ruling. Nothing automatic clears a stale flag; only
   `wb verify` does.
3. **Approval binds to state.** Approving a mockup records
   the internal-state snapshot it covered (values + hash).
   A later state change derives a visible "not covered"
   flag until re-approval; an approval is never silently
   extended to a state it did not cover.
4. **Overlay rule.** Project repos never depend on the
   harness: they build, test, and run with the viewer
   absent. The viewer never imports project code; it reads
   project *data files* only. If a project ever NEEDS the
   viewer, that is a defect in the project.
5. **Data never migrates.** Project data (registry DB,
   entries, archive) stays in the project repo that owns
   it. This repo holds tooling only, plus its own
   project-zero data under `workbench/` (untracked, like
   every project's).
6. **The board is a view.** It derives from todos, plan
   headers, and the review queue. It is never a fourth
   store, and plan steps / todos are never copied into one
   another's stores.
7. **The parser never drops content.** A plan region the
   parser cannot structure passes through as a markdown
   block, flagged as source format (§8.2).
8. **Self-contained artifact.** Everything the artifact
   needs ships with its build; nothing is fetched from a
   CDN at runtime.
9. **Server write surface is exactly two things:** guarded
   file saves (sha-checked, config-gated, default OFF) and
   lib/ mutation endpoints. Nothing else writes.
10. **Deploy/publish stays a platform step on the owner's
    verbatim word.** Editing data in the viewer is the owner's
    direct action at his own keyboard and is recorded as
    such; it is not publishing.
11. **One schema, every repo (the owner).** Every
    adopting repo's registry DB carries the SAME schema
    (§4, §14): one schema definition, one `user_version`
    lineage, owned by lib/. No per-project schema forks or
    extensions. Project specificity lives in row values,
    declared state schemas, references, and files — never
    in new tables or columns. This is what makes the
    interactivity in §14 uniform: the same gestures, verbs,
    and refusals work identically against any repo.

## 2. Adoption contract — the manifest

A project participates by carrying ONE tracked file at its
repo root, `workbench.yaml`. That file is the project's
whole adoption cost and the only tracked trace that it
participates.

Format: a restricted YAML subset — flat `key: value` lines,
`#` comments, blank lines ignored; plain scalars only (no
nesting, no lists, no anchors). Unknown keys are a hard
parse error, so typos surface instead of silently doing
nothing. All paths are relative to the repo root and must
not escape it.

| Key        | Required | Meaning |
| ---------- | -------- | ------- |
| `name`     | yes | Display name |
| `slug`     | no  | URL/id slug; default: directory name |
| `registry` | no  | Registry DB path — Entries + Todos live here |
| `plans`    | no  | Plan-files directory → Plans + Board |
| `mockups`  | no  | Entries dir; default: `entries` beside the registry |
| `archive`  | no  | Archive dir; default: `archive` beside the registry |
| `catalog_origin` / `catalog_generality` / `catalog_use_case` | no (all-or-nothing) | The manifest's catalog classification (§17) |

Sections degrade independently: absent `registry` → no
Entries/Todos for that project; absent `plans` → no Plans;
a missing `finished/` subdir is an empty plan archive, not
an error. No manifest = invisible to the sweep (opt-in by
layout). Removing the manifest, or the root from the sweep
config, un-discovers the project and changes nothing in it.

The project's data — registry DB, the generated
`registry.json` beside it, `entries/`, `archive/` — is
**untracked** in the project repo (gitignored). Entries are
transient workspace material; the durable record of a landed
design is the project's own SPEC/plan amendment (§9), never
the registry.

Creating the registry is the project's step, when it wants
Mockups/Todos: `wb --project <slug> init` (or the first
`wb add` creates it).

### 2.1 The staging project — the designated pre-home

One swept project is designated the pre-home for workbench
items that do not have a proper home yet: plans, bundles,
mocks, and artifacts whose canonical project does not exist
yet — above all, a plan whose work creates a new repo, which
needs somewhere legitimate to live until that repo exists.
The staging project is an ordinary project under this
contract (same manifest, registry model, and plan syntax);
nothing in the harness special-cases it.

An item leaves staging by graduation, a deliberate recorded
move: a plan or bundle's files move into the target
project's `.plans/` and the plan gains a `Graduated:` header
line; an entry is created in the target through `wb add`
(then, for entry-dir entries, its files are copied over and
`wb verify --accept-drift` binds the fingerprint) and
archived in staging in the same pass. Registry rows are
never copied between databases directly. Every graduation
is logged in the staging project's `GRADUATIONS.md`, and
the full procedure lives in its README. New work that will
create its own repo starts staged and graduates when the
repo exists.

The staging project stays separate, with its own git repo;
it is not part of this repository. This repo carries its
seed files under `templates/staging/` (manifest, README,
graduations log, ignore rules) so a fresh clone of the
harness holds everything needed to recreate it.
`ops/bootstrap-staging.sh`, run on setup, materializes the
seed as the sibling staging project — its own `git init`
with a founding commit, plus the registry via `wb init` —
when the project does not exist yet, and is a no-op when
it does. Only the seed is carried here; staging's live
data (plans, registry, entries) stays in the staging
project itself, per the rule that data never migrates.

## 3. Discovery — the sweep

Discovery is a config-driven sweep. No per-repo path is ever
hardcoded in the viewer.

Sweep mechanics:

- The sweep walks each configured root to a bounded depth.
  A directory containing the manifest file at its top level
  IS a project: it is recorded and never descended into.
- Pruned names are never entered (default prune list in
  the config table below).
- The sweep runs at server start and on explicit rescan
  (`POST /api/projects/rescan`). `wb projects` runs the
  same sweep locally — it imports lib/ and is not an HTTP
  caller. There is **no filesystem watcher in v1**.
- Sweep results are cached for `sweep_ttl_s`.

Server configuration is one seam — env (`WB_VIEWER_*`) wins
over the config file (`config.json`) wins over defaults:

| Key | Default | Meaning |
| --- | ------- | ------- |
| `host` / `port` | `127.0.0.1` / `8902` | Bind (8791 is the git viewer's) |
| `workspace_root` | null → parent of this repo | Derivation base |
| `sweep_roots` | null → `[workspace_root]` | Roots to walk |
| `sweep_manifest` | `workbench.yaml` | Manifest filename |
| `sweep_max_depth` | 3 | Depth bound under each root |
| `sweep_prune` | `.git`, `.venv`, `.venv311`, `node_modules`, `__pycache__`, `var`, `.artifacts`, `agents` | Never entered |
| `sweep_ttl_s` | 15 | Sweep result cache |
| `file_editing_enabled` | `false` | Guarded file saves |
| `peek_max_bytes` / `peek_max_lines` | 204800 / 2000 | Peek + save caps |
| `feed_lock_timeout_ms` | 250 | Per-project feed lock budget |
| `state_dir` | `state` | Lock, logs, edit backups |

`GET /api/health` reports the resolved config (with hash)
and the last sweep's project list, and `GET /api/config`
the resolved config — "why doesn't it see my repo?" is
answered from the server, not from guesswork.

### 3.1 One identity — sweep + census

Discovery runs two enumerations over the same ground —
the manifest sweep above and the git census (every `.git`
under the workspace root) — and §21 joins them into ONE
identity space. The canonical key of a checkout is its
resolved git common dir; only the main checkout carries
the project, and linked worktrees ride as its checkouts.
A manifest project and the census record for its main
checkout are the same project; a census main checkout
with no manifest is a repository-only project (§21). The
join is a backend derivation served ready (§7,
`/api/projects-index`); no client re-derives it.

## 4. Registry — the per-project data model

Each project owns ONE SQLite registry DB, at the path its
manifest declares — and every such DB, in every adopting
repo, carries the identical unified schema defined below
(§1.11, §14): the schema in this section is not a template
each project adapts; it is the one schema lib/ creates and
migrates everywhere. Scope note: the unified schema is the
*workbench registry* schema only. A project's own
application databases, if it has any, are that project's
internal business — the viewer never reads them, and they
are not part of this spec.

Storage discipline (borrowed from proven
stores in this workspace): schema via `PRAGMA user_version`
migrations; WAL + `busy_timeout` on every connection; ONE
short `BEGIN IMMEDIATE` transaction per mutation; per-row
`version` compare-and-swap — a stale version fails naming
the newer state, never a silent overwrite. Stdlib `sqlite3`
only. Every lib function takes an explicit db path, so tests
run on temp fixtures and no caller depends on ambient state.

### 4.1 `entries` — one row per entry

(schema `user_version` 1)

- `id` — slug, primary key; also the folder name under the
  entries or archive dir. Slugs are stable identity; titles
  are display only.
- `title`; `kind` (`mockup` | `prototype` | `test-route` |
  `component-variant` | `storyboard` | `artifact`). The
  first five are the design kinds; `artifact` is the
  disposition-sheet kind. All six are labels in the one
  Entries collection (§8.5): every lifecycle function
  operates on any row regardless of kind, and no feed,
  route, or section discriminates by kind — the
  collection boundary that was drawn at the feed retired
  in the unification, and it never lived in
  the schema.
- `status` — the RULED status (§5); `gate` — for hard-gate
  entries, the named blocker.
- `ruling_text`, `ruling_date` — the ruling, in brief
  (verbatim where short), and when.
- `spec_ref`, `plan_ref` — cross-references into the owning
  project's own spec/plans.
- `source_kind` (`entry-dir` | `artifact-slug` |
  `external`), `source_ref` — where the mock lives if not a
  local folder.
- `entry_dir` — current relative path; the row and the
  folder move together, in the archive operation.
- `main_file` — the file the fingerprint covers.
- `content_sha256` — fingerprint of the entry's main file;
  cheap to recompute; detects silent drift of the file under
  its metadata.
- `config_path` — optional per-entry config file inside the
  entry dir, editable through the same guarded save as the
  mock file itself.
- `state_schema` (JSON) — the entry's declared internal
  state (§8.1); `state_json` (JSON) — its current values.
- `created_at`, `updated_at`, `status_changed_at`,
  `last_verified_at` — timestamps (UTC ISO-8601); staleness
  math reads these.
- `archived` (0/1), `archived_at` — archive is an orthogonal
  flag, NOT a status: an archived canonical is still
  canonical, just not in the active tree.
- `superseded_by` → `entries.id` — the variant-chain link.
- `version` — CAS counter, bumped on every mutation.

Mock files stay files: one folder per entry under the
project's entries dir. The DB holds metadata, pointers, the
fingerprint, and the declared/current state — never blobs.

### 4.2 `history` — append-only audit + review log

`id`, `entry_id`, `ts`, `actor` (`cli` | `viewer` |
`stale-check`), `verb`, `field`, `old`, `new`, `note`.
Every mutation appends its event; nothing is ever updated
or deleted here. This log answers "when did this stop being
canonical, and who said so?"

Review dispositions are history rows (verb `review`,
`new` = JSON `{disposition, comment?, state_sha256?}`); an
approval's state snapshot rides in that row, and approval
coverage (§1.3) is derived from the latest approval row.
Reviews already recorded stay readable in the log. The
viewer takes no new reviews (retired): an
artifact's answers travel as the kit page's Copy payload
pasted back to the owning thread and transcribed from
there (§5.1) — the paste-back is the transport, the
transcription is the record.

### 4.3 `todos` + `todo_events`

Todos live in the same per-project DB, in their own tables
(one store per project, separate tables, so entry history
stays entry-pure).

`todos`: `id` slug PK, `title`, `status` (`todo` | `doing`
| `done`), `notes`, `link_kind` (`plan` | `step` | `entry`
| null), `link_ref`, `created_at`, `updated_at`, `version`.
A todo may link to a plan, a step, or a mockup entry; a link
is a reference, never a copy. `todo_events` mirrors
`history` for todos, with the same shape.

### 4.4 `registry.json` — generated export

Beside each DB sits `registry.json`: a generated canonical
fold of the DB (entries + history + todos, sorted keys),
stamped with its computation time and per-entry derived
staleness. Never hand-edited; never a second source of
truth. Every mutation regenerates it. `wb rebuild`
reconstructs the DB from it losslessly — the fresh-clone /
disaster path, and the standing proof the export is
lossless.

### 4.5 Archive mechanics

`wb archive` does, in order: (1) move `entries/<slug>/` →
`archive/<yyyy>/<slug>/` (year bucket, so the archive never
goes flat either); (2) in one `BEGIN IMMEDIATE` transaction
set `archived=1`, `archived_at`, `entry_dir`, bump
`version`, append the history row; (3) regenerate the
export. If (2) fails after (1), the row still points at the
old path and `wb validate` reports the mismatch as a
finding with its repair (`wb archive --resume` completes
the row update) — the failure is loud, never silent.
`wb unarchive` reverses it. The viewer defaults to the
active set; the archive sits behind a toggle, searchable
like everything else.

## 5. Status model — ruled vs derived

### 5.1 Ruled status vocabulary (fixed)

| Status | Meaning |
| ------ | ------- |
| `canonical` | Approved design intent — an approved mock is an exact spec |
| `implemented` | Canonical, now built in the owning project |
| `deferred` | Ruled: later |
| `unexplored` | Experiment; no ruling; NOT design intent |
| `hard-gate` | Blocked on the named `gate` |
| `abandoned` | Superseded or dead; kept for history; never resurrected silently |

Rules:

- A status changes only through a mutation carrying a
  ruling note. `canonical` and `hard-gate` transitions
  additionally require the ruling / gate name at the lib
  level, whoever the caller is.
- "Active" = the non-archived set (any ruled status,
  `archived=0`). Archive is orthogonal (§4.5).
- "Superseded" = `abandoned` WITH `superseded_by` set; the
  link is what distinguishes superseded from merely dead.
- "Stale" is NOT in this vocabulary (§5.2).

For kind `artifact` (§8.1) the same vocabulary reads
against the item's question set, which is its declared
`state_schema`; selections are its `state_json`. The
answer act is the owner's use of the item's own page:
the kit page's Copy payload ({artifact, answers,
unanswered, feedback}) is pasted back to the owning
thread, which records the answers into the registry
through lib/ — the viewer offers no answer or approval
surface of its own (its review disposition retired;
§1's approval-binds-to-state survives as the
recorded-history semantics of reviews already taken):

- `unexplored` — questions open; no answer recorded.
- `canonical` — answered: the recorded answer set is the
  ruling of record.
- `implemented` — the answers have been transcribed /
  applied in the owning project.
- `deferred`, `hard-gate`, `abandoned` — as above.

Rendering of the question set happens in the item's own
page (the choice kit, §8.1); the StateControls
decision-block form (context/component-contracts.md#statecontrols)
remains the form contract for the component specimen
that still renders it.

Durability rule for this kind: registry data is untracked
and prunable by design, so an answer set is not done
until it is transcribed into the owning project's durable
records; the item's `spec_ref` / `plan_ref` names the
transcription target. Only after transcription does the
item move to `implemented`, then archive, then prunable.
A message about an item is a ping, never the record.

### 5.2 Derived staleness

Computed at read time (viewer, `wb stale`, export) from:
`age_days` = now − `created_at`; `days_since_verified` =
now − `last_verified_at`; `drift` = `content_sha256` ≠
current file hash (the file changed after its metadata was
last verified — a stronger signal than age).

Per-status thresholds decide the verdict. Built-in defaults
(as implemented): `unexplored` unverified > 30 days → "may
be stale"; `canonical`, `deferred`, `hard-gate` unverified
> 90 days → "verification due"; `implemented` and
`abandoned` never stale-flag (their truth lives in the built
project / history). Thresholds are overridable per project
via a `thresholds.json` beside the registry DB, read
through lib/.

A stale flag is a prompt for a verify action — `wb verify`
re-fingerprints the entry and, when the hash matches (or the
drift is accepted), sets `last_verified_at` = now. That is
the ONLY thing that clears a flag. `wb stale` is read-only
against ruled data: it may append a check-run record to
history (actor `stale-check`, no field changes) and must
never change status, `last_verified_at`, or any ruling.

## 6. The `wb` CLI

`wb` is a thin caller over lib/ (argparse verb subcommands);
it has no logic of its own. Project selection:
`wb --project <slug> <verb>`, or the project is inferred
from the working directory's `workbench.yaml`.

Entry verbs: `projects` (list what the sweep finds;
`--rescan` forces a sweep), `init`, `add`, `list`, `show`,
`set`, `set-status`, `supersede`, `verify`, `archive`,
`unarchive`, `stale`, `validate`, `export`, `rebuild`,
`set-state-schema`, `set-state`, `review`.

Todo verbs: `todo-add`, `todo-list`, `todo-set-status`,
`todo-set`.

Plus `print-schedule` — emits the staleness-check job
definition for a platform scheduler, IF one is later ruled;
the harness builds the tool, not the schedule.

Progress schedules for long work: arming is automatic
(the owner's ruling) — a move to `doing`
arms the per-todo progress schedule at the default
`15m` cadence in the same write whenever the todo
declares neither a cadence nor the opt-out, so
monitored work never depends on a remembered flag
(the short default catches dead or erroring work
earlier). `wb todo set --progress <cadence>`
overrides the cadence;
`--no-progress` records the explicit opt-out
(`progress_check: off` — no schedule, no stall
derivation, no doctor finding). The schedule lives in
the `progress_check` / `progress_armed` front-matter
fields; a move to done or blocked disarms in the same
write. And `wb progress`
serves every project's armed todos with their derived
stall verdicts as JSON — the single read a driver
consumes. Since the owner's auto-create
commission the harness also created the schedule
itself: arming wrote a scheduler-registry entry
(`lib/progress/schedule.py`; the scheduler server's
registry is files, rescanned every tick) whose command
was `wb progress-check <id>` at the todo's cadence, and
disarming deleted it. That rendering is retired
(supervision plan Step 6): the scheduler
no longer fires progress-check — the attention tick's
armed rows are the check now — and the harness only
deletes lingering entries (`wb progress --sync-entries`
is the retirement sweep, run only at the coordinated
cutover; the doctor flags any entry still standing as
drift). A progress verdict is only ever
read from a pinned context: `wb progress-check` fails
loud (exit 2) when an unpinned invocation's id is
absent from the ambiently resolved project — a todo id
names one project's store only, so an ambient miss is
no verdict at all, while a pinned miss keeps the quiet
orphan zero. (The staleness check's
`print-schedule` remains platform-scheduled.) The
same arming also writes the todo's row into the
owner-attention service's armed registry
(`lib/progress/attention.py`: one JSON row per armed
work item in that repo's `var/armed/`, carrying the
work item's handle — its todo id — its program, and
its cadence; the opt-out writes no row, a terminal
move retires it, and `wb progress --sync-entries`
reconciles the rows alongside the entry sweep), so
supervision attaches at work start with no
hand-authored job per program; the attention
evaluator consumes the rows, the harness only writes
and retires them. A program's standing bundle may
also carry the goal contract (`contract.md` in the
bundle directory: Program, Objective, Complete
when, and Work record filled per program; Blocked
only when, Cadence, and Continuation verbatim from
the template — `lib/plans/bundles.py` holds the
text, `wb bundle contract` writes it). Where a
bundle carries a contract, arming verifies its
completeness: an incomplete contract refuses the
arm, naming the empty field, before any write; a
bundle with no contract arms as before. The bundle
record serves the parsed contract with its
completeness verdict. The
arm / run / disarm contract lives in
`context/ai-workflow-rules.md`.

Semantics that bind every verb:

- `add <slug>` creates the entry dir + row; status starts
  `unexplored` unless `--status` + `--ruling` are given.
- `set-status <id> <status> --ruling "…"` — ruled
  transitions; canonical / hard-gate require the ruling
  note / gate name; the approve / set-status path runs the
  uniformity validators (§10) — a failing entry cannot
  transition to canonical.
- `supersede <old> <new>` is ONE operation: old gets
  `superseded_by` = new and status → `abandoned`, with
  `status_changed_at` + history rows on both entries.
- `set --expect-version` performs the per-row CAS (§4).
- `validate` runs the validator registry (§10); nonzero
  exit on any finding.
- Every mutation regenerates `registry.json` (§4.4).

## 7. The companion server

One server per workspace — not one per project. Stdlib
Python (`http.server`), loopback only, binds per the config
seam (§3; default 127.0.0.1:8902). Always on, supervised:
systemd unit + watchdog + healthcheck (git-viewer pattern).
The server's job is nearly free — it serves the artifact's
feeds — so there is no cold start to pay per use.

The server is an HTTP layer only: routes, feeds assembled
from lib/ reads, guarded file saves, and mutation endpoints
that delegate to lib/. If a write is missing, it is added
to lib/ first (§1.1).

API (the feeds the artifact consumes):

- `GET /api/health` · `GET /api/config` · `GET /api/projects` ·
  `POST /api/projects/rescan`
- `GET /api/projects/<slug>/entries` (`?archived=1`) ·
  `GET /api/projects/<slug>/entries/<id>` ·
  `GET|POST /api/projects/<slug>/entries/<id>/file` ·
  `POST /api/projects/<slug>/entries/<id>/action`
  (`{verb, ...}` → lib/ mutation, actor=viewer)
- `GET /api/projects/<slug>/plans` ·
  `GET /api/projects/<slug>/plan?path=` ·
  `POST /api/projects/<slug>/plan/resolve`
  (`{path, base_sha256, answers}` → sentinel-question
  answers written into the plan file via the guarded
  save)
- `GET /api/projects/<slug>/todos` ·
  `POST /api/projects/<slug>/todos` (`{verb, ...}`) —
  the cross-project todos view assembles the per-project
  feeds client-side; the `GET /api/todos` aggregate was
  dropped with the board monolith's lineage
- `GET /api/projects/<slug>/board` (one project's board
  portion; the board screen assembles portions
  client-side)
- `GET /api/projects-index` — the unified project index
  (§21): adopted and repository-only projects in one list,
  each row carrying its checkouts, its code summary, and
  its tracking record; workspace exposure totals ride in
  the header block
- `GET /api/projects/registry` ·
  `POST /api/projects/registry` — the tracking registry,
  keyed by canonical project id (§21)
- `GET /api/projects/code/<id>/status|files|file|history` ·
  `GET /api/projects/code/<id>/dataset[/rows|/stats]` ·
  `POST /api/projects/code/<id>/file` (guarded save, §7.1) ·
  `POST /api/projects/code/<id>/dataset/sql` — the Code
  facet (§21): `<id>` is the canonical project id (a
  manifest slug, or the main checkout's census id for a
  repository-only project; the id may contain slashes, so
  the tail dispatches on its final segment), and
  `?checkout=<census id>` selects a linked-worktree
  checkout (default: the main checkout). The retired
  `/api/repos` family is removed, not aliased (§21).

The whole HTTP surface lives under `/api`, with ONE
exception (byte-route plan):

- `GET /raw/<slug>/entries/<id>/<path...>` — an entry's file
  bytes served verbatim as a document, under the file's own
  content type. Guards are the entry reads' guards:
  containment to the entry dir, secret-shaped paths refused
  (403), a 16 MiB payload bound (413). Errors are plain text
  under the same status conventions; successes are never
  JSON.

The route's consumer is the artifact server, never a
client: the companion's loopback address resolves on the
reader's own device, so no client surface may navigate to
it (the shipped loopback frame read
ERR_CONNECTION_REFUSED on the owner's phone — the route
was healthy, the address was the device's own). The
bridge carries a raw sibling contract (wbRaw) beside the
JSON one: the same socket, the body carried as base64 with
its content type, so the artifact server can fetch an
entry's exact bytes for the stage's in-viewer render
(§8.5): the render action returns them in its envelope
and the client renders the page itself, in the app — no
hosted copy, no external address. (A hosted blob mirror
of the tree was tried and retired the same day: its URL
was not viewable on the owner's phone.)

The 15 legacy unprefixed patterns were served as exact
aliases for one published checkpoint cycle after the
unification and were removed in the following cycle (the
unification plan's Step 8); they now return 404.

Conventions: request input is validated and parsed before
any logic runs. Success payloads carry `captured_at`;
failures are `{error}` with these status conventions:
400 bad input, 404 unknown project / entry, 409 stale sha
or version, 403 editing disabled / secret path, 413 over
caps.

Per-project failure containment: every project feed is
built independently; a locked or broken DB degrades only
that project's payload (`degraded: true` + reason), never
the request. Feeds read with a short lock timeout
(`feed_lock_timeout_ms`); mutations use the normal one.
Server state (`state/` in this repo) is runtime only:
instance lock, logs, one-generation edit backups, health
file.

Reconciliation: on serve, the server reconciles DB rows
against the entries/ + archive/ trees — a folder with no
row, or a row whose folder is gone, surfaces as a viewer
banner + a `wb validate` finding, guarded so a transient
scan failure reports "unknown", never mass-flags.

### 7.1 Guarded file saves (git-viewer v2.1 mechanics)

- Behind `file_editing_enabled`, default OFF — a fresh
  deployment is read-only.
- A peek returns content + `sha256` + `editable` +
  `editable_reason`; caps (`peek_max_bytes` /
  `peek_max_lines`) apply — an over-cap file is never
  editable.
- A save is a POST carrying the peek's `base_sha256`;
  mismatch answers 409 with the current hash and writes
  nothing.
- Writes are atomic (temp file + `os.replace`, mode
  preserved) with a one-generation backup.
- Secret-shaped paths are refused before existence is
  checked.
- Every save is recorded in the entry's history
  (actor=viewer).

## 8. The artifact — one viewer, the project sections + Code

(Title amended per §21: the Repos destination
is retired; the per-project sections are Overview,
Entries, Plans, Todos, Board, and Code.)

A single self-contained artifact serves every project and
every entry (§1.8). It reaches the server over a raw
`node:net` socket from its privileged handler — the hosting
daemon's egress proxy breaks loopback fetch (the git repo
viewer's documented trap; designed for from day one). The
client never hardcodes the server host/port; they come from
artifact settings. Deploy is a drift-guarded copy from this
repo's `viewer/` (canonical) to the runtime tree, then a
separate builder publish pass (§1.10).

### 8.1 Entries

Per project: the registry browser — every kind in one
collection (the unification, §8.5) — ruled status chip +
derived stale badge per entry, filters, archive behind a
toggle.

Review happens here (§4.2):

- Dispositions: **approve / needs-changes / mark-stale**,
  each with an optional comment, as lib/ mutations
  (actor=viewer) under the same ruling-note discipline as
  the CLI — the viewer collects the note in its confirm
  dialog.
- A **triage lane**: entries awaiting review — unexplored,
  stale-flagged, or needs-changes with unaddressed
  comments — presented as one queue, so a session starts
  from the queue, not from archaeology.
- **Internal state:** each entry declares a state schema
  (toggles, variant selectors, data modes — e.g.
  empty/with-content, density, stacking on/off). The viewer
  renders controls for the declared state; the state is
  edited live, the mock re-renders against it, and only
  then is it approved — approval binds to that snapshot
  (§1.3).

### 8.2 Plans

Each project's plan dir, rendered FORMATTED, not raw
markdown: header (status, parent, rulings) as structured
fields; steps with their files / verify / done-when blocks
rendered as blocks; finished plans (`finished/`) in an
archive view. Raw markdown is one click away (source view)
but never the default.

The server parses a plan into a structured document
(fields, sections, step blocks, mermaid sources); fenced
```mermaid blocks arrive as diagram source and render
client-side — **lazily**, only on pages whose plans contain
diagrams. A diagram that fails to render falls back to its
source as a code block — never a blank hole.

Degradation rule: a plan that does not match the house
format renders whole as formatted markdown; any region the
parser cannot structure passes through as a markdown block,
flagged in the UI as source format (§1.7).

### 8.3 Todos

Per project (`GET /api/projects/<slug>/todos`); the
cross-project view assembles those portions client-side.
Stored in
each project's registry DB (§4.3), managed by the `wb`
todo verbs and editable in the viewer through the same
lib/ mutation path. Plan steps are NOT todos and are never
copied into the todo store.

### 8.4 Board

A kanban over what is in progress, from exactly three
sources:

- **Todo cards** — columns by todo status (todo / doing /
  done). The ONLY draggable cards: a drag is exactly a
  todo-status mutation, and nothing else.
- **Plan cards** — placed by their plan's header Status
  (draft → To do, in progress → Doing, complete /
  superseded / in `finished/` → Done). They show step
  counts, not step state: per-step state does not exist in
  the house plan format and v1 does not invent it (a
  step-marker convention is a future extension, out of
  scope). Derived — read-only on the board.
- **Review queue** — registry entries awaiting
  disposition (§8.1), as their own lane. Each card carries
  its entry's kind and opens in the Entries collection.
  Derived — read-only on the board.

Acting on a derived card opens its source (the plan, the
review item), where the action lives. The board shows no
card whose source record does not exist (§1.6).

**Delivery (heavy-feed batching, 2026-11-01).** The board
is NOT served by one monolith call. The client assembles
it from one portion per project
(`GET /api/projects/<slug>/board`): portions render as
they land, one project's failure degrades only its own
portion, and a project scope fetches only its own
portion. A portion carries card projections — only the
fields the cards render; bodies, raw markdown, and step
lists stay in the section feeds — and its done lanes are
paginated (`done_offset`/`done_limit`, page size
`board_done_page`): the lane totals ride in `counts`, and
the client's done-lane expander pages further slices in.
The legacy `/api/board` monolith was dropped in the
threadpool fan-out pass (2026-11-03): legacy and unused
surfaces are removed, not carried — the route, its
action, and its derivation are gone, and portions are
the only board surface.

**Refresh (cache-refresh, 2026-11-05).** Feeds are
cached against what they derive from. A per-project
content fingerprint — a stat walk of the project's
`.plans` tree and manifest, recomputed with every
sweep — keys the board, plans, and todos feed caches
(the board key also carries the project's registry
state, an input to its review queue): an unchanged
fingerprint serves the cached payload; a moved one
serves stale while one background thread recomputes.
The home feed treats a moved combined fingerprint the
same way; the repos census keeps its TTL, as git state
has no file fingerprint. Every cached payload stamps
`captured_at`, and the polling sections show its age.
The client's Board, Plans, and Todos sections poll on
the same 30 s cadence as the rest of the shell, and a
shell refresh control (`POST /api/refresh`) forces the
sweep and busts every feed cache, so a manual refresh
never waits out a bound.

### 8.5 The unified collection (2026-11-10)

Per project: ONE collection — Entries — for every
registry item. Until this unification, kind `artifact`
items were served by their own feed into a sibling
Artifacts section beside Mockups; the boundary retired
because the split no longer described the corpus (every
registered entry was kind `artifact`; the design-kind
feeds served zero rows) and the two surfaces had
converged — one entry model, one lifecycle, one stage.
Kinds are labels now (§4.1): one feed
(`GET /api/projects/<slug>/entries`), one list, one
drill-in serve every kind; no data migrated (the kind
column keeps its values), and `wb artifact new` keeps
stamping kind `artifact` — it routes nowhere special.
Old `#/p/<slug>/mockups|artifacts` hashes land on the
unified section with their item segment preserved.

An `artifact` item is admitted iff it awaits or records
an owner disposition (§0); its questions live inside the
item's own page (the choice kit carries the question,
feedback, and Copy-JSON contract in-page), and the answer
record is the kit payload transcribed by the owning
thread (§5.1) — the viewer offers no review disposition
over any entry (retired 2026-11-10; recorded review
history still renders in the log cards).

The detail stage shows the entry's page itself, in the
app: the getEntryPage action fetches the main file's
exact bytes over the bridge's raw contract from the
companion's byte route (§7) and returns them in its
envelope; the client renders them unmodified as a
document in a frame sandboxed to scripts only
(`sandbox="allow-scripts"`, opaque origin — the page
cannot reach the viewer, the viewer cannot reach into
the page). No navigation away, no download, no hosted
copy: freshness is per open (the fetch keys on the
entry's recorded fingerprint), and a refused page —
secret-shaped, over the byte route's bound, bridge
down — renders its reason in the stage, never a partial
page. A page that reaches for sibling files cannot
resolve them in-frame (an opaque origin has no base
URL); every page on record is a self-contained single
file, and a multi-file entry declares no-render with the
reason shown (owner ruling, 2026-11-10). The stage's
earlier forms all retired on 2026-11-10: the peek-fed
scriptless frame (its byte source was capped text), the
loopback iframe (a loopback address resolves on the
reader's device, never on the companion's machine), and
the hosted blob mirror (its URL was not viewable on the
owner's phone). If the in-viewer render fails on the
owner's device, the armed fallback is a scripted static
install with a takedown — specified in the in-viewer
render plan's appendix, built only on that verdict.

Per-item messages anchor to the entry; exhibit
annotations select into the recorded-state summary
beside the stage for every kind (the stage's document
itself is scripted and opaque, so it is never selected
into). View modes are the storyboard and the contact
sheet; supersede pickers scope to the project's entries;
the lib supersede operation stays kind-blind.

## 9. Mockup authoring + promotion

Uniformity is an authoring discipline, checked by
validators (§10): every mockup renders inside the standard
frame; uses the shared kit and theme tokens only (no
private styling systems); declares its internal state in
the standard schema form; exposes variants as state, never
as duplicate files; and keeps explanatory prose out of
exhibits (titles, labels, data, section headers only —
explanation lives in the review/decision record, not the
exhibit).

Promotion path — a mockup becomes a project's built design
only through: status → `canonical` (a ruling) → an
amendment to the OWNING PROJECT's own spec → build in that
project → status `implemented`. No direct copy-paste
promotion skips the owning project's spec. Test routes for
design experiments live in the project's entries dir,
never as routes in the project's production code.

## 10. Validators

Validation is a registry of small validator functions
collected in one `ALL_VALIDATORS` tuple in lib/ — a
registry + `wb validate`, not a second gate program. A
project MAY run `wb validate` as a leg of its own gate;
no project is required to have the viewer installed (§1.4).
Findings fail like any other gate finding.

The v1 registry checks:

- Status vocabulary — every entry's status is in §5.1.
- Supersedes links resolve and are acyclic.
- Archived flag ⇔ folder location agrees (§4.5).
- Content fingerprints match (drift is reported, §5.2).
- Entry dirs all have rows, and rows all have dirs
  (reconciliation, §7).
- Mockup uniformity (§9): state schema declared and
  well-formed, and declared state values conform to it;
  standard frame; kit/token usage only; no variant files;
  no explanatory prose in exhibits.
- Artifact question-completeness (kind `artifact` only):
  state schema declared and well-formed, and every field
  that declares a question carries a valid recommendation
  (one of the field's options, or a boolean for a toggle).

Uniformity scopes per kind. The design discipline (§9)
binds the design kinds; kind `artifact` binds
question-completeness instead — an explainer page is prose
with its own styling by design, so the frame, kit/token,
variant-file, and prose checks do not run on it. Both
kinds keep the schema well-formedness and entry-dir /
main-file presence checks. Validators never fork per
project — the scope is the kind, everywhere.

An entry failing the uniformity validators for its kind
cannot transition to canonical — the approve / set-status
path runs them (§6), so a non-uniform entry cannot be
approved by accident.

## 11. Fundamentals (approved 2026-10-25, with amendments)

Wired in on the owner's approval (2026-10-25) from the
fundamentals proposal
(`2026-10-25-workbench-viewer-fundamentals.md`, the design
record document),
which is the normative detail source for full token tables,
contrast ratios, and rationale; this section records the
fundamentals as spec. Two amendments are the owner's, made at
approval: **multiple themes, not just green** (§11.1), and
the **themes-folder CSS organization** (§11.2). The
proposal's defaults on font (§11.3) and default theme mode
(§11.1) are wired in as proposed and remain flippable by
ruling; the product name remains the working name
`workbench-viewer`.

### 11.1 Theme system — modes × palettes

- **Modes:** dark (design-led) + light (full peer), both
  descended from the dashboard classic token sets (dark
  surfaces `#171912 / #21241b / #2a2e21`; light `#edeee3 /
  #f7f7ee / #e4e5d3`). Default follows the OS, with an
  in-app Auto / Dark / Light toggle persisted as a UI
  preference. Mockup preview wells carry their own
  light/dark toggle per frame — a mock is judged in the
  mode it was designed in.
- **Palettes (the owner's amendment):** the viewer provides
  DIFFERENT THEMES, not just the olive/green one. A palette
  theme is a selectable token-set variant over the same
  semantic roles (§11.2): it changes the accent and surface
  family as one coherent set. **Olive is the default
  palette** (`--ui-accent` `#4b5320` light / `#9db45c`
  dark), not the only one; further palettes (e.g. a teal in
  the git viewer's family) are added as theme files under
  the same contract. Switching palettes is a UI preference,
  like the mode.
- **What never varies by palette:** the status system —
  Okabe–Ito hues, one per ruled status, always dot + glyph
  + word (§5.1 must render distinctly in every palette);
  the ruled = filled-chip vs derived = outline-badge shape
  split; and the contrast discipline — every palette must
  pass the same contrast verification in both modes before
  it ships. Danger red is reserved for errors and
  destructive actions in all palettes.

### 11.2 Tokens + themes-folder organization

- Tokens are `--ui-<category>-<role>` CSS custom
  properties in three tiers (primitive → semantic →
  component); source of truth is a DTCG-format
  `tokens/tokens.json`; Style Dictionary is not adopted.
  All components use tokens — no hardcoded values.
- **Organization (the owner, 2026-10-25):** the generated CSS
  ships as a `themes/` folder — an entry CSS file that
  `@import`s one file per palette theme (each scoped to
  its root selector, e.g. `[data-palette="olive"]`, with
  mode variants inside), generated from `tokens.json` and
  checked in, generator in the build. This works in this
  workspace's artifact stack — proven by the git viewer's
  `theme.css` on the same Tailwind v4 build: local
  `@import`s are inlined at BUILD time into the single
  output stylesheet, so the bundle stays self-contained
  (§1.8); `@import`s sit at the top of the entry file;
  fonts are bundled woff2 via local `@font-face`, never a
  URL import; theme switching is selector switching over
  the one shipped bundle — never a runtime stylesheet swap
  or fetch. **Fallback:** if the build proof ever shows
  imports not inlined (or import order breaking the
  Tailwind cascade), the organization reverts to the
  proposal as-is — one generated `theme.css` — with the
  same tokens and the same multi-palette provision.
- Spacing `{4, 8, 12, 16, 24, 32}`; radius 6 (controls),
  10 (cards/frames), 12 (panels/lanes), 9999 (chips).

### 11.3 Typography

Inter (variable, bundled woff2) for UI — tabular figures
for data; IBM Plex Mono (bundled woff2) for codes, slugs,
hashes, paths, timestamps only. House type scale
12 / 14 / 16 / 18 / 20 / 24. Bundled, zero runtime fetch
(§1.8) — loading the fonts from a CDN at runtime is not
permitted in the built viewer, whatever a preview does.

### 11.4 Views, storyboard, flow

Rail + top-bar shell (1600px canvas). Mockups: storyboard
grid, 300px tile minimum, + contact-sheet mode, with the
drill-in (state panel, approval, disposition bar, review
log). Plans: reading view — structured step blocks,
degradation banner for non-conforming plans (§8.2). Todos:
a list. Board: lanes with the Review lane first; only todo
cards draggable (§8.4). Component libraries and Storybook
are not adopted (Storybook's stories/Controls patterns
are); the kit is hand-built from tokens.

React discipline (the owner, 2026-10-25 — the monitor's
standing rules applied to this artifact): **design
fundamentals first** — every component's appearance is
specified per variant × per state (in tokens) before it
is coded, Button's variants (primary / secondary / danger
/ ghost) × states (default / hover / active /
focus-visible / disabled) being the canonical example;
**props contracts** — typed props, data in via props,
events out, components never fetch; **components, not
monoliths** — one component per concept and file, sections
compose the kit and own no private chrome; source files hold
the 800-line cap (tools/length.py; context/code-standards.md); **buttons from
ONE shared kit**; and **scrollbars are one thin global
rule** in the themes CSS, never styled per-component.

### 11.5 Frontend dependencies + `viewer/` layout

React 19 + Tailwind CSS v4 + `@tanstack/react-query`;
`marked` + DOMPurify (degraded-plan rendering only);
`mermaid` ^11, lazy chunk, `securityLevel: 'strict'`,
token-themed; `highlight.js` lazy for source view, styled
from tokens only. No CSS-in-JS, no component library. The
backend stays Python stdlib (§7). The `viewer/` internal
layout is the fundamentals proposal §9 tree, with §11.2's
`themes/` folder replacing its single generated
`theme.css`.

The two functional constraints from the placeholder era
stand unchanged: each ruled status renders DISTINCTLY and
derived staleness renders as a badge beside the status,
never as a status (§5); and the artifact is fully
self-contained (§1.8).

## 12. Conformance — how each claim is proven

- **Harness core:** lib tests on temp project fixtures —
  two projects side by side, mutations isolated per DB,
  export/rebuild round-trips lossless, a canonical
  transition without a ruling note is refused, the todo
  lifecycle walks clean from the CLI alone.
- **Parser:** round-trips the real plan corpus (the
  founding plan, subplan 09, an adopting project's master
  plan) — every step block lands in the structure, no step
  silently dropped; a mermaid fence yields its diagram
  source intact; a non-conforming plan reconstructs whole.
- **Server:** with two projects registered, every feed
  answers; a locked DB degrades that project's feed only;
  a wrong-sha edit returns 409 and writes nothing; the
  watchdog revives a killed server.
- **Viewer:** a plan with a mermaid diagram renders the
  diagram (not the fence text); a broken diagram shows
  its source block; dragging a todo card performs exactly
  the todo-status mutation; plan and review cards cannot
  be dragged and open their source instead.
- **Overlay:** an adopting project is green with the
  viewer present AND with it absent (founding-plan Step 7
  verifies this both ways, for project zero and for the
  first adopting project).

## 13. Resolved questions (formerly open)

All resolved (the owner, 2026-10-25), each from a hard lesson
in the monitor repo — recorded with its lesson so the
reasoning is not re-litigated:

1. **Name: `workbench-viewer` is FINAL** (repo, artifact
   slug, unit, env prefix). Lesson: the monitor's mocks
   that were renamed or re-slugged late shipped as `-2`
   artifacts with muddied provenance, and a rename left
   open ("System") lingered for days — names lock BEFORE
   publish, and this name is already consistent across
   the repo, server, unit, and config.
2. **Cross-links with the git repo viewer: INTERNAL
   NAVIGATION** (absorption plan,
   2026-10-28-git-viewer-absorption — supersedes the
   earlier link-only ruling). The git repo viewer's job is
   absorbed (§0): one artifact, one server, and a project
   and its repo are views of the same record, linked
   internally. Lesson: the monitor consolidated onto ONE
   dashboard and the git viewer onto ONE artifact for all
   repos — surfaces that tried to be two tools became
   neither; the absorption keeps one tool per job by
   making the jobs one tool's.
3. **Staleness check: NOT scheduled in v1.** `wb
   print-schedule` emits the definition; enabling a
   schedule is a later, explicit ruling. Lesson: the
   monitor's crons that touched shared state (lease TTL,
   cert pickup) each needed their own explicit go, a
   cadence ruling, and a coordination fix — build the
   tool, not the schedule.
4. **Palette #2: TEAL**, descended from the git viewer's
   shipped, verified teal token set — values adapted in
   build Subplan 02 with the same contrast verification,
   not invented fresh. Lesson: the monitor's own theme.css
   already ships multiple themes (classic + launchpad +
   office) built by reusing proven token families; new
   hues are where contrast debt hides.
5. **Lint/format: BIOME adopted** for the viewer (lint +
   format for TS/CSS/JSON, one pinned version, config
   in-repo; build Subplan 03). Lesson: the monitor's
   dashboard drift incidents — a deploy clobbering
   space-side enhancements, builder changes living only
   in the space until a pull — are what a workspace with
   no format/lint standard produces: unreviewable diffs
   and two sources of truth. One pinned formatter makes
   every diff mechanical to review.
6. **This SPEC is TRACKED in the viewer repo.** Lesson
   (the harness rule the monitor program adopted): a
   ruling that lives only in an untracked file does not
   survive a fresh clone — and §2's own logic requires it:
   mockup data is untracked BECAUSE the spec amendment is
   the durable record; a durable record that is itself
   untracked is no record.

Earlier resolutions, recorded so they are not re-opened:
todos live in the registry DB (§4.3); board sources are
exactly the three in §8.4; mockup registry data is
untracked in the adopting project (§2); the server is
always-on (§7); review happens in the viewer (§8.1);
another-project is registered (§0); fundamentals are approved and
wired in (§11), including multiple palette themes (not
just green) and the themes-folder CSS organization with
its fallback.

## 14. Unified schema + uniform interactivity (all repos)

(Ruled by the owner, 2026-10-25: all repos carry a unified
SQLite schema, and interactivity is uniform across any repo
that adopts the harness — determined here for any repo, not
for one project.)

### 14.1 The unified schema rule

- There is exactly ONE registry schema: the tables in §4
  (`entries`, `history`, `todos`, `todo_events`), defined
  once in lib/ (`SCHEMA_V1` and its successors) and stamped
  with `PRAGMA user_version`. lib/ creates it identically
  in every adopting repo and migrates it in lockstep: a
  schema change is a harness change — a new user_version
  shipped in lib/ and applied to every project's DB by the
  same code path — never a local edit in one repo.
- Any tool built against schema version N (the CLI, the
  server, the viewer, a project's gate leg) works against
  ANY project's DB at version N, unchanged. Cross-project
  feeds (§7) are possible because of this, not despite the
  per-project DBs.
- A need that seems to require a project-specific table or
  column is a design question for THIS spec (does the
  unified schema grow a general column?) — it is never
  resolved by forking one repo's schema. The escape valves
  that already exist are general by design: `kind` values,
  `state_schema` / `state_json` (per-entry declared state,
  §14.4), `spec_ref` / `plan_ref` / link references, and
  files under the entry dir.
- The `artifact` kind value (§4.1) is this escape valve in
  use: a whole collection entered through one new kind
  value, with no schema change, no `user_version` bump,
  and no project fork. (It entered as a sibling collection
  behind a feed split; the 2026-11-10 unification retired
  the split, and the value rides as a label in the one
  collection — the valve's point stands: the schema never
  moved.)

### 14.2 The uniformity test

An interaction is UNIFORM — part of this section — if and
only if it can be defined entirely over the harness
contract: the manifest (§2), the unified schema (§4), the
plan files, and the entry files — with no reference to what
the adopting project IS (its domain, its application, its
own data). If an interaction needs project semantics, it
belongs to that project's own application and spec, and it
never appears in the viewer (§0, out of scope).

### 14.3 The uniform interaction catalogue

The same interaction, with the same name, gesture, and
result, in every adopting repo. Channels: **V** = viewer,
**C** = `wb` CLI, **S** = the same lib/ mutation served by
the server (V and S are one path, §1.1).

The browse, review, lifecycle, state, and files
interactions in this catalogue apply to the one Entries
collection, over every kind (§4.1): one feed serves all
kinds, so counts, filters, and triage are whole-store
honest, and the gestures over an entry are identical
whatever its kind.

Discover & orient:

- List the swept projects; switch project context; rescan
  the sweep. **[V/C]**
- Read per-project health: degraded-with-reason when a
  project's DB is locked or broken, healthy otherwise —
  one project's state never masquerades as another's. **[V]**
- Combined cross-project views (todos, board) with the
  project always labeled. **[V]**

Browse & inspect entries:

- List entries; filter by ruled status, kind, archived,
  staleness, triage reason; open one entry. **[V/C]**
- Read an entry's full append-only history / review log. **[V/C]**
- See, beside every status chip, the derived badges:
  stale verdict with its reason (age / unverified / drift),
  and approval-coverage ("not covered") when the current
  state has outrun its approval. **[V/C]**

Review (the triage workflow):

- Work the triage lane: unexplored + stale-flagged +
  needs-changes-unaddressed, as one queue. **[V]**
- Dispose: approve / needs-changes / mark-stale, each with
  a comment, recorded in the entry's log. **[V/C]**

Lifecycle mutations (all ruling-disciplined):

- Add an entry; edit its settable metadata (title, gate,
  ruling text, spec/plan refs, config/main-file pointers);
  set status WITH a ruling note; supersede (one operation,
  both entries historied); verify (re-fingerprint — the
  only stale-clearing act); archive / unarchive (folder
  move + row update as one operation). **[V/C]**

State interactivity (schema-driven, see §14.4):

- Render an entry's controls FROM its declared
  `state_schema` — toggle, selector, and mode controls are
  generated, never hand-built per entry or per project.
- Edit state live; the entry re-renders against it; the
  approval-coverage badge updates by derivation. **[V/C]**

Files:

- List an entry's files; peek a file (content + sha +
  editable + reason, under the caps); guarded-save a file
  or its config through the sha-checked path, when editing
  is enabled. **[V/C-adjacent: peek/save are lib/ `files`
  functions behind the server + viewer]**

Todos:

- Add; list per project or combined; filter by status;
  edit fields and notes; set status; link to a plan, a
  step, or an entry. **[V/C]**
- On the board, drag a todo card between columns — the
  drag IS the status mutation, with the same history
  record as any other channel. **[V]**

Plans & board:

- List a project's plans (+ finished archive); open a plan
  structured; toggle to source view; diagrams render (with
  source fallback); a non-conforming plan renders whole. **[V]**
- Board placement is identical everywhere because it is
  derived from the same inputs: todo status, plan header
  Status, review queue (§8.4). Derived cards open their
  source; they never accept edits on the board. **[V]**

Integrity (available, and identical, for every repo):

- Staleness report; drift flags; reconciliation banners
  (folder-without-row, row-without-folder); validator
  findings; regenerate the export; rebuild the DB from the
  export. **[V/C]**

Uniform refusals are part of uniform interactivity — the
same "no" everywhere: a canonical / hard-gate transition
without a ruling note / gate name is refused; a uniformity
failure blocks canonical; a stale version or sha answers a
conflict naming the current state and writes nothing; a
secret-shaped or over-cap file is not editable; a locked
DB degrades only its own project's feed.

### 14.4 What varies per project (parameters, not interactions)

These differ between repos WITHOUT creating new
interactions — they are data the uniform interactions run
over:

- Entry content itself (the mock files), entry `kind`, and
  titles/refs (`spec_ref` points into THAT project's spec;
  the gesture of following it is uniform).
- Each entry's declared `state_schema`: the SET of controls
  differs per entry; the control TYPES, their rendering,
  and the edit → re-render → approval-coverage behaviour
  are uniform. Rendering includes the question form: a
  field declaring a `question` renders as a decision
  block whose select options are full-width rows carrying
  the recommended badge and the option's explanation
  inside the row — each fact stated once — for every
  entry in every project.
- Per-project staleness thresholds (`thresholds.json`, §5.2):
  values differ; the verdict mechanics do not.
- Which sections a manifest declares (§2): an absent
  section is uniformly absent, never a project-specific
  substitute.
- The Entries collection (§8.5) rides the manifest's
  `registry` declaration: it exists exactly where the
  registry exists, under the same declaration — it has no
  manifest key of its own.

### 14.5 What is NOT uniform (by design)

- Anything defined over a project's own application data or
  domain actions (its records, its computations, its
  workflows): that interactivity belongs to the project's
  own app, under its own spec. The viewer never grows a
  per-project panel, verb, or gesture — a request for one
  is resolved either as a general harness interaction
  (defined over §14.2's contract, added for ALL repos) or
  as out of scope for the viewer.
- Project-zero dogfooding and any single project's
  adoption order create no precedents that bind other
  repos beyond this section.

## 15. The choice kit (2026-11-08)

Choice-bearing studies are not hand-rolled pages. The kit at
`templates/choice-kit/` is one self-contained static page
driven by a JSON spec: sections, plus choices declared once
(`toggle`, `single`, `multi`, `slider`, `input-text`,
`input-number`). A section's `controls[]` renders a choice
inline beside its content; the summary renders the same
choice over the same state — one declaration, many views.
One Copy button emits one JSON payload; feedback mode
annotates targets with events disabled. `wb artifact new
<slug>` scaffolds an entry (kind `artifact`) from the kit and
derives its registry `state_schema` from the spec; `wb
artifact build <slug>` re-embeds an edited `spec.json`. The
contract of record is `templates/choice-kit/README.md`.

Answer state (2026-11-08): a choice is answered only when
the reader changes it or commits it — a displayed default
is never an answer. The payload is
`{artifact, answers, unanswered, feedback}` with `answers`
holding answered choices only and `unanswered` naming the
rest. The bar carries an answered counter plus two controls:
Commit current (adopt everything shown as answered) and
Clear all (answers reset to defaults and unanswered;
feedback untouched). Persistence stores `{values, answered}`;
a first-version record (bare values) loads with nothing
counted as answered, so an upgrade never discards a pick
nor promotes one silently.

## 16. Entry attribution (2026-11-08)

Every mockup/artifact entry carries its owner link and its
class, so scripted cleanup can work mechanically: schema v2
adds `owner_thread` (the owning chat's id — the stable key),
`owner_label` (a display snapshot), and `deploy_class`
(`standard` by default, or `deployed`). A `deployed` entry
is live: never stale by class, excluded by the cleanup's
scripted leg from the field alone. Repo attribution needs
no field — the registry is per-project. Mutations ride the
one path (`wb set-owner`, `wb set-class`, `--owner-thread` /
`--class` at add time); the doctor's `entry-owner-missing`
class lists unclaimed live entries as the backfill queue.

Plan link (owner's addition, 2026-11-08): the entry's
`plan_ref` — the plan/bundle it was made for — is the
attribution ANCHOR. The plan already carries the lifecycle
status the cleanup consumes: the entries feed serves each
linked entry a derived `plan_link` block
({found, bundle_id, path, archived, status, terminal}),
resolved by `resolve_plan_link` against the project's own
plans corpus; `terminal` (the plan declares a finished-work
status, or sits in finished/) is the disposition signal —
an entry whose plan is terminal is a removal candidate on
evidence, never on age. Repo derives through the plan's
project (the entry's own registry). `owner_thread` remains
the route for anything the plan signal cannot settle,
because plans do not record their thread. A plan_ref that
resolves to nothing is doctor class `entry-plan-missing`:
a broken anchor is surfaced, never treated as a
disposition.

## 17. Classified catalog — manifests and generated entries

The manifest is this system's adoption unit, classified
under the same axes as the scheduler's schedule catalog
(the classified-schedule-catalog plan): adopting a
project is copying the manifest template
(`templates/manifest/`) and filling its fields — the
manifest's own fields are the adoption's declared
parameters.

A manifest may carry its classification in three flat
keys — `catalog_origin`, `catalog_generality`,
`catalog_use_case` — all-or-nothing, values from the
shared vocabulary (the scheduler registry's axes: origin
hand | machine | per-session; generality generalized |
parameterized | deployment-specific; use_case a
lowercase hyphenated label). The format is flat by
design (§2), so the axes ride in flat keys; what is
shared is the vocabulary, not the nesting. The
classification of record for an adopted manifest is
hand / parameterized / work-tracking. Classification is
descriptive, not activating: an unclassified manifest
discovers and behaves exactly as before.

Entries the harness generates (the ui-progress family)
carry the classification layer on the entry itself: a
`catalog` block (origin machine, generality
deployment-specific — the writer owns their lifecycle
and no copy is offered, use_case work-tracking) and a
machine-form `source` stamp naming the writer, the
project, the todo, and the entry's source class
(project | fixture). A fixture-classed machine entry
must never reach the live registry: the harness refuses
it at render, and the scheduler's loader refuses it
again at validation — the classification-layer close of
the fixture-entry leak.

## 18. Classification read for venue consumers (2026-11-09)

`GET /api/projects/<slug>/classification` serves the
todo/classification inputs a venue-side consumer (the
harness connector's workbench tool) judges escalations
against, as ready state: per project, every todo across
the active bundles with its status, its raw
`progress_check` field, the opt-out derived explicitly,
its arming stamp and last update, plus the progress
derivation (cadence, last activity, missed checks, the
stall verdict) for the armed set. The derivation is the
harness's own (the progress report module), computed in
the backend; a consumer never parses a todo file. The
armed-row half of "armed" — the attention row for the
todo — is the attention service's own state and is
joined by the consumer, exactly as the home read joins
the two; the endpoint serves the todo-side inputs only.
(The scheduler-entry half is retired, Step 6.)
A project with no plans dir serves `available: false`.

## 19. Completion criterion and standing viewer rules

(Recorded 2026-11-18 with the port; the rulings are the
owner's, 2026-10-25, previously carried outside the SPEC.)

- **Completion criterion:** everything discussed is
  implemented — no parked leftovers. The pull request is
  the LAST step of a body of work, gated on the mobile
  variant landing.
- **Published mockup = build approval:** anything that
  had a mockup can be built; a published mockup is the
  approval to build it.
- **Vanished references are typed, honest, and gone:** a
  zero-commit repo is first-class; a deleted worktree
  reads as a typed honest-gone result. Raw git stderr
  never reaches the UI.
- **Annotations, v1 shape:** an annotation is a message
  plus a nullable `selection` JSON; raw offsets are
  refused (400). Viewing an entry never acknowledges it.

## 20. Publish trees and datasets

(Recorded 2026-11-18 with the port; outcomes of
2026-10-28 / 2026-10-31, previously carried outside the
SPEC. The staging project and its graduation model are
§2.1.)

- **Publish trees are THREE, not two:** the runtime
  tree, the canonical source tree, and the published
  artifact are distinct trees. Publishing is a byte-copy
  under the SYNC contract (`viewer/SYNC.md` in the
  standalone repo's layout), never a re-render.
- **Datasets are read-only DuckDB views** over
  registered files — never a second store. Peek-time
  highlight markers (`[[ui-hl:...]]`) ride the same
  read path.

## 21. Consolidation — one Project, Git as its Code facet (2026-11-20)

The Repos destination was a v1 artifact: the absorbed git
repo viewer kept its own list, detail routes, API family,
feed blocks, and registry keys inside the viewer, parallel
to the project the same checkout already was. This
section retires that split.

- **One object.** The Project is the only top-level
  object. Its canonical id is the manifest slug where a
  manifest exists, else the main checkout's census id.
  Identity is git common-dir identity (§3.1); a linked
  worktree is a checkout of its project, never a peer.
- **Two membership classes, one index.** An adopted
  project carries `workbench.yaml`; a repository-only
  project is a discovered main checkout with no manifest.
  Both appear in the one Projects index
  (`GET /api/projects-index`); a repository-only project's
  work sections render honest absence, and its Overview
  serves the Code facet. Checkouts under the scratch
  roots are excluded from the index rows and counted in
  its header; their Code detail stays servable by direct
  route.
- **Code is a section.** `#/p/<id>/code` joins the
  per-project section grammar with Status / Files /
  History tabs and a checkout selector where more than
  one checkout exists. Guarded editing (§7.1) and the
  dataset console keep their existing gates unchanged —
  consolidation changes addressing, not authority.
- **The backend serves the unified shape.** The index row
  carries the code summary (branch, head, dirty counts,
  sync, exposure) derived from the census derivations;
  Code detail is served per project + checkout on demand
  (`/api/projects/code/<id>/…`, §7). The feeds document
  carries the index as `projectsIndex` and no longer
  assembles `repos` / `repoDetails` blocks.
- **Tracking is project-keyed.** The registry record and
  the observation history are keyed by canonical project
  id behind `/api/projects/registry`; the store stays the
  harness's central state files (repository-only projects
  have no per-project DB, and project data still never
  migrates). Legacy census-id keys migrate once, folding
  worktree keys into their project.
- **Exposure totals** (repos tracked, unpushed commits,
  uncommitted work, local-only) are computed over
  canonical main checkouts only and ride the index
  header — worktrees never double-count.
- **Legacy addresses.** `#/repos/<id>` hashes map at
  parse time to the owning project's Code section (the
  retired-segments precedent, §7); the `/api/repos`
  routes are deleted, not shimmed.
