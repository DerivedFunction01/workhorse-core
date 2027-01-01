# Pipeline gate

## Purpose

The one home for the gate legs the four systems used to
copy per repo (canonical owner: the pipeline
gate). The repo-root `check.py` composes each package's
declared legs into its gate through this package's
`runner.py`; it does not invoke per-repo check files.
Verdicts are recorded against tree SHAs by the runs the
gate is fired through (the venue runner's gate jobs).

## Contracts

- **Components, one implementation each.** `linecap.py`
  (the line cap, repo-scoped: 800 lines,
  a file at the cap passes; a 700-line creep band lists
  non-test files on every run and bans growth past the
  file's committed count at HEAD; the root check runs it
  once over every tracked code file in the tree — coverage
  is by default, declared nowhere; the scheduler's
  `git ls-files` enumeration survives in its package form),
  `portability.py` (the
  portability/denylist scanner, lifted from the scheduler;
  fed by one untracked denylist per deployment),
  `livingdates.py` (the living-dates scanner: tracked
  living docs carry no dates — incident-narrative ISO
  dates in docstrings, comments, and docs are findings),
  `dateuniqueness.py` (one shared date helper per intent
  per cluster — no divergent local copy),
  `pathdiscipline.py` (the tracked-path discipline leg),
  `staticlegs.py` (ruff format/lint and the policy-scanner
  leg), `isolation.py` (the test-isolation state hash),
  `foldercensus.py` (the folder census: tracked files per
  folder over the tracked-only enumeration; warn 16 / fail
  24 in the composed gate's config; single-kind family
  folders are exempt by gate.json declaration and always
  reported),
  `targeting/` (the AST test-targeting mechanism:
  snapshot, prose-only
  exclusion, reverse import lineage, explainable reasons),
  `venvbuild.py` (one `find_uv`, one venv builder,
  parameterized by per-package config). Three more
  components run repo-scoped by default, in the line cap's
  form — the root
  check executes each once per run, their recorded
  exceptions ride this package's repo leg declarations
  (`repolegs.py`) as
  data, and no package declares coverage:
  `writeruniqueness.py` over every tracked Python source
  in the tree (the repowriteruniqueness row),
  `importisolation.py` for every composed pipeline
  package automatically (the repoimportisolation row),
  and the scanner-runner contract (`staticlegs.scanners`)
  over every package carrying a `scanners.py` module,
  discovered from the tree (the reposcanners row).
- **Declarations are data.** Each package names its legs
  in a `gate.json` beside its code; the app frontends'
  legs are served-by declarations in `frontends.json`
  (served by the app suites and the kit — declared, never
  re-implemented here). A package's own legs (scheduling's
  validate/census) ride as command data in its declaration.
- **Every leg verdicts.** Execution runs every declared
  leg in declared order and each leg verdicts
  independently: a red leg never leaves later legs
  unverdicted, and the package verdict is the
  conjunction. A leg filter (`check.py --legs`) is
  diagnostic in selection only: it narrows which legs
  run, never how they verdict.
- **Verdict parity is the standing proof burden** for any
  change to a component: the composed gate reproduces
  each package's own gate verdict on the same tree.

- **Component contracts, distilled.** The per-component
  invariants the prose caps displaced from the module
  docstrings, kept here:
  - `pipeline/gate/argvidioms.py`:
    - **Guards the parse graph.** Not gate.writeruniqueness (the write graph) and not gate.importisolation (the import graph): this leg guards where argv may be turned into behaviour. The unified implementations (pipeline/platform/argv.py, pipeline/platform/argv.sh, tools/argv.mjs) are the homes and are never scanned, and neither is this component, whose own text carries the shapes as data.
    - **Banned idiom shapes.** membership-flag-test: a `"--flag" in <argv>` membership test (Python, AST); the membership value take and the boolean membership scan share the shape, and both silently miss the equals form and every near-miss token. index-flag-extraction: a `.index(...)` call on an argv-shaped expression; it crashes on a trailing flag and never sees the equals form. known-args-forwarding: a `parse_known_args` call; unknown tokens forwarded instead of refused. argparse-abbreviations: an `ArgumentParser(...)` construction without `allow_abbrev=False`, judged only where the surface is a census entry point; argparse is otherwise a legitimate library shape. single-dollar1-flag-test: a `[ "$1" = "--flag" ]` shell test; the flag honoured in exactly one position, a typo silently selecting the default behaviour. argv-membership and argv-index: `process.argv.includes(` and `argv.indexOf(` in JS.
    - **Census entries are notes, never failures.** An audited entry point recorded in pipeline/platform/argv_census.json whose record stands migrated false reports its findings as notes under the census kind, and a census entry with no matching pattern is not a stale-exception finding; a record flipped to migrated true judges its file in full. The census is read from the platform package's argv_census.json when it stands under the scan root; a run whose root has no census judges without it.
    - **Declared seams cut both ways.** Reliance without declaration is an ordinary finding, and a declaration whose file carries no matching pattern is itself a finding (stale-exception, at lineno 0). An entry for a file outside the scanned package is not judged by that run.
    - **Findings name file + kind, never content.**
    - **Direct forms only.** The Python checks are AST-level over direct forms and the shell and JS checks are token-level over the literal shapes: a membership test against a variable holding a flag literal, or an index take on an argv copy under another name, is a flow pass's business, not this leg's. A file that does not parse yields no Python findings here; it fails the legs that compile it.
    - **evaluate() row shape.** Rows are every finding: (relpath, lineno, kind, declared), with declared the covering declaration's kind or None; failures are the undeclared findings plus the stale declarations.
  - `pipeline/gate/dateuniqueness.py`:
    - **The family map is data.** date_families.json beside the module names each family's homed modules and exports, the sanctioned private copies (function-level, each with its reason), and the out-of-scope file classes; extend the map there, never in the module. Homes are per cluster: one owner per intent per cluster.
    - **Shape rules are the census's counting rule.** Applied in order, first match wins: normalize (an isinstance datetime guard and a fromisoformat call, returning both the guarded argument and a parse-derived value); parse (fromisoformat or strptime, every call in PARSE_OK, some return parse-derived); epoch (some return contains a .timestamp() call, every call in EPOCH_OK); now (datetime.now/utcnow or time.time with only NOW_OK calls, or a strftime(gmtime()) Z-stamp); format (some return contains .isoformat() or .strftime(), no parse call, every call in FORMAT_OK). The leg's count and the census's count are the same number from the same tree.
    - **Consumers are never findings.** A function that uses date operations inside a larger computation, or composes a home (iso(now()), a delegation to the home's parse), is a consumer, not a copy.
    - **Declarations cut both ways.** A declared finding is reported as a note and never fails the leg; a declaration whose scanned file no longer carries a matching pattern is itself a finding (stale-exception). An entry for a file outside the scanned package is not judged by that run.
    - **Out of scope.** The test class (a tests/ path segment or a test_*.py basename; local helpers in test modules are fixtures) and the deployed class (pipeline/venue/adapters/**, standalone by construction) are never scanned. The client (TypeScript) surface's per-view homes are recorded in the map as data; this component parses Python only.
    - **Direct forms only.** The scan is AST-level over direct forms; a helper assembled through variables (the parse callable held in a name, machinery split across functions) is a flow pass's business. A file that does not parse yields no findings here; it fails the legs that compile it.
    - **CLI form.** `python3 -m gate.dateuniqueness [--root DIR]`; exit 0 = no undeclared findings, 1 = findings, 2 = usage error. Standalone, the scanned package's dateuniqueness leg declaration adds its exceptions to the component data; under the runner, the leg's exceptions are passed in.
  - `pipeline/gate/fixturebudget.py`:
    - **Manifest update is the approval surface.** Growth past the recorded face is legitimate only by updating fixture-manifest.json in the same change with its reason restated; the leg's failure is what forces that update.
    - **Shrinkage never fails.** A recorded file that shrinks, and same-size content changes such as a sanitization that keeps the shape, never fail; the next deliberate manifest update records the new face.
    - **Generic mechanism.** The leg reads the population and the manifest only; no fixture name is hardcoded in it.
    - **Exit codes.** 0 = population within the recorded face; 1 = growth past it or an unreasoned manifest; 2 = usage error.
  - `pipeline/gate/fixturehome.py`:
    - **One home owns fixture creation.** Fixture directories come from testsupport.scratch_dir / synthetic_repo and repos are born through testsupport.synthetic_repo / synthetic_repo_at, which own the init and the fixture identity that makes commits work; the home owns creation, teardown, and the reaping of residue from interrupted runs, so a leak class is cured once, in the home.
    - **Two AST checks.** mkdtemp (a tempfile.mkdtemp call, attribute or bare imported name) and git-init (a list/tuple literal whose subcommand is "init", or a command string carrying "git" followed by "init" passed to a command-execution call). A commit message of "init" is not the subcommand and is never a finding; other git verbs (add, commit, worktree, clone, checkout) operate on the home's repos and are not findings.
    - **Population exclusions.** The home itself (pipeline/testsupport.py) is not in the test population and is never scanned; specimen sources embedded as string constants in scanner tests are text, not call or list nodes, and are never findings.
    - **Declarations cover hand-driven git verbs only.** A suite whose subject is repo construction itself is declared in the leg declaration in the paths-discipline form ({"path": repo-relative, "kind": the ruling's name}); its directories still ride the home. A declaration whose file is scanned but carries no finding is itself a failure (stale-exception).
    - **CLI form.** `python3 -m gate.fixturehome [--root DIR]`; exit 0 = no undeclared findings, 1 = undeclared findings or stale exceptions, 2 = usage error. The repo form's population is the whole tracked tree's test sources, and its exceptions live once, in the gate package's repo leg declaration.
  - `pipeline/gate/foldercensus.py`:
    - **Tracked files only.** The census counts the tracked enumeration (git ls-files --cached at the repo root); untracked staging in a working tree is not the tree the verdict names.
    - **Every folder counts by default.** A folder is never registered into the census; a family declaration in a package's gate.json ({"path", "kind"}) is the exception form, covers exactly that path or, with a trailing "/**", its whole subtree, and never exempts the folder from being reported.
    - **Thresholds are gate config.** Warn and fail values are declared on the foldercensus leg in the gate package's gate.json; the module's defaults stand only when no declaration does.
  - `pipeline/gate/foreigncensus.py`:
    - **The literal is never reported.** A finding names its surface and location only; matched content is withheld.
    - **Jobs roots are name-only.** Entries under a venue jobs root are censused by path name only — a job's run state is the runner's working surface, not census text — so a foreign job still shows as an unrecorded folder name at the root.
    - **The census governs the whole tracked surface.** Tracked contents stand first, with commit messages and untracked state as additional surfaces. The repo gate leg reads commit messages over HEAD's history only and states that exclusion here; the scheduler's cadence pass reads all three surfaces, tracked contents through the specimen population, and covers every local branch.
    - **Exit codes.** 0 = no findings; 1 = findings, or an unprovisioned denylist; 2 = usage error.
  - `pipeline/gate/contracttokens.py`:
    - **Contract tokens, not names.** A programme's complex binds in tracked code through its contract tokens: env-var prefixes, machinery input names, state-home paths. Those specific strings are what the leg convicts; a programme's public name is vocabulary, not a token, and is never planted.
    - **The plant is provisioned like the denylist.** The ground is named by STARTER_CONTRACT_TOKENS_FILE or stands at pipeline/platform/state/contract-tokens.txt, with contract-tokens.repo.txt beside it as the repo layer. A missing plant is an error, never a skip.
    - **The token is never reported.** A finding names its file and line only; matched content is withheld.
    - **Delimitation rule.** A token convicts where the neighbour on each side is not an ASCII letter or digit, unless the token's own edge on that side is not alphanumeric either: a token ending in a non-alphanumeric (an env prefix's trailing underscore) carries its own delimiter, and a token that is a strict prefix of a longer identifier never convicts.
    - **Exit codes.** 0 = no findings; 1 = findings, or an unprovisioned plant; 2 = usage error.
  - `pipeline/gate/importisolation.py`:
    - **Guards the import graph between surfaces.** Not gate.isolation, the test-isolation state hash; the names stay visibly distinct because the invariants are distinct. The scan is AST-level over every tracked Python source in the package. The pipeline packages import by their directory names, so the package names are the import roots: attention, dispatch, evaluation, gate, platform, registry, scheduling, venue, workrecord.
    - **Never findings.** Relative imports (they resolve inside the package by construction), imports of the package's own root, and stdlib and third-party roots: anything outside the composed package list.
    - **Exception schema.** A declaration is {"path", "root", "kind"} in the package's own gate.json, on the importisolation leg itself: path the importing file, package-relative, exact path with no globs; root the one sibling root the declaration covers in that file; kind the ruling's name, carried into the output. An entry missing a field is not a declaration, and a package with no gate.json, no importisolation leg, or no exceptions key behaves exactly as without the mechanism.
    - **Declarations cut both ways.** A finding whose file and imported root match a declaration is a note, never a failure; a declaration whose file is scanned but carries no import of the declared root is itself a failure (stale-exception, at lineno 0); a declaration naming a file the scan does not cover is not judged by that run.
    - **The Findings list carries the notes.** Findings holds the failing rows only; exceptioned imports ride on its .notes attribute ((path, lineno, root, kind) rows) and the stale declarations' kinds on .stale_kinds, both for the render.
    - **Declarations travel with the package.** The component reads them from the package root it is invoked with; the runner's per-package dispatch passes only the roots. The repo leg passes exceptions explicitly (package-relative paths): the recorded exceptions live once, in the gate package's repo leg declaration, rebased per package by the runner; the per-package leg declarations are retired.
    - **The platform name collision.** One sibling name, platform, is also a stdlib module name; the pipeline platform package carries no __init__.py at its root, so a bare import of the name resolves to the stdlib module even with pipeline/ on sys.path. This leg flags the root by name regardless; a package that means the stdlib module while declaring this leg says so in review.
    - **Direct forms only.** Dynamic imports (importlib.import_module with a literal or computed name, __import__) are not import statements and are not judged by this leg. A file that does not parse yields no findings here; it fails the legs that compile it.
  - `pipeline/gate/isolation.py`:
    - **Parameterization.** The guard is parameterized by a base root, the state subpaths under it, and the first path components to exclude (the attention form: the state tree minus the venv directory inside it).
    - **Snapshot form.** Keys are base-relative POSIX paths; values are SHA-256 digests.
  - `pipeline/gate/jobregistry.py`:
    - **Registry update is the approval surface.** A new job is legitimate only by updating job-manifest.json in the same change, with the reason restated there.
    - **Removal never fails.** A job removed from the tree never fails this leg; the next deliberate manifest update records the new set.
    - **Generic mechanism.** The leg reads the population and the manifest only; no job name is hardcoded in it.
    - **Exit codes.** 0 = every job folder recorded; 1 = an unregistered job or an unreasoned manifest; 2 = usage error.
  - `pipeline/gate/linecap.py`:
    - **No register and no allowlist.** Git is the baseline: a band file's baseline is its committed line count at HEAD, read via git show, and a working-tree count over that baseline is a finding.
    - **Suites are exempt from the band only.** A test suite grows by cases, not by behaviour mixture, and stays under the hard cap; shared test infrastructure is not a suite and stays in the band, wherever it lives.
    - **Enumeration asymmetry.** The repo population is tracked files (git ls-files --cached), with a find fallback applying the same extension and skip rules in a git-less tree; the surviving per-package scan() form enumerates cached + others (--exclude-standard) because a pre-landing check on a package counts the file about to be added. The folder census deliberately counts tracked files only.
    - **Enumeration completes.** The scan reports every finding, noting enumerated files missing from the working tree, instead of dying mid-loop; ScanResult's missing field carries those files.
    - **CLI form.** `linecap.py [--root DIR] [--cap N] [--band N] [--tracked] [--ext .py,.ts]`; exit 0 = no findings, 1 = findings (over cap, or a band file grown past its committed count).
  - `pipeline/gate/livingdates.py`:
    - **Data is not a document.** Dates as data (string literals, fixtures, specimens, served values) pass; code inside a document (fenced blocks and inline code spans) is data in the same way, the doc form of a string literal, and is never a finding.
    - **Config comments are comments.** The hash comment family (a .gitignore file, TOML, YAML, CFG, INI) is in the population; its values are never a surface.
    - **Archives by convention only.** Finished plans and run-log or dated-log directories are excluded by directory convention, never by a register of exempt files; a directory named by a date is a dated log by its name alone.
    - **Repo-scoped, declared once.** The population is the whole tracked tree from the repo root (git ls-files); the leg is declared once in the gate package's declaration and executed over the repo root, never per package, since a per-package declaration would rescan the whole tree for every package.
    - **No declaration mechanism.** Every finding is a failure, so rows and failures are the same list of (rule, relpath, lineno).
    - **CLI form.** `python3 -m gate.livingdates [--root DIR]`; exit 0 = no findings, 1 = findings, 2 = usage error. Standalone, the root defaults to the current directory; under the runner, the repo root is passed in.
  - `pipeline/gate/pathdiscipline.py`:
    - **Paths modules are the derivation home.** Any file named paths.py or paths.sh is the one sanctioned derivation; it is never scanned, and a packaging change touches only the resolvers.
    - **Bootstrap exemption.** An expression that loads a paths module by path derives nothing of its own; it is how a consumer reaches the spine before the spine is importable. The package's env home (env.py) is a spine module of the same class: loading it by path is bootstrap, not derivation.
    - **Module-relative reads pass.** A single-level derivation from a module's own directory (dirname(abspath(__file__)), Path(__file__).parent) to its own sibling assets never leaves the module's directory and is not flagged.
    - **Declared exceptions never fail.** Per-file or subtree declarations in the leg's config are reported marked with their kind; test trees are the standing declaration, and subtrees a parallel lane owns may be excluded entirely.
    - **Text-level limit.** The scan is text-level: a derivation mediated through a variable assigned in one statement and climbed in another is the census's flow pass, not this leg.
  - `pipeline/gate/registerrequired.py`:
    - **The tracked set is closed.** Agreement between the tracked jobs surface and its register alone would let any entry ratify itself; the set carries the generic system set only and does not grow by job creation — a new job is a declaration in the untracked overlay, never a tracked-tree change.
    - **Amending the register never cures an owner.** A tracked job owned outside SYSTEM_OWNERS fails even with a matching register entry; admitting a new system owner is a gate-code change, reviewed as one.
    - **Generic form only.** The register carries ids and classes in generic form; instance entries live in the deployment's untracked overlay and never stand in it.
    - **The owners mapping.** owner_bound's `owners` maps each tracked .yaml file name to its declared owner value, or None when the declaration carries no owner line.
    - **Uncovered write surface is a finding.** Auto-commit machinery and ordinary adds are how ignored-in-intent files become tracked in fact, so every known write surface is probed with git check-ignore.
  - `pipeline/gate/repolegs.py`:
    - **Runner re-exports.** runner.py re-exports the repo-leg names defined here; check.py calls them through runner.
    - **Coverage is never declared.** Each repo leg runs over the whole tracked tree by default; a leg's declaration carries values and recorded exceptions only.
    - **Scanner population is stated.** The scanner-runner leg discovers every composed package (gate.json) carrying a scanners.py module at its root, and prints the population either way.
  - `pipeline/gate/staticlegs.py`:
    - **Command shapes.** Ruff format runs [python, -m, ruff, format, --check, *targets] (without --check under fix); ruff lint runs [python, -m, ruff, check, *targets] (with --fix under fix).
    - **Scanner invocation is declaration data.** The runner module and the argument form ("root" passes the package root path; "none" passes nothing) are named by the package declaration, because the two reference houses differ on exactly that seam.
    - **Runner owns reporting.** Each function runs its command in the package root and returns the exit code.
  - `pipeline/gate/targeting/__init__.py`:
    - **One name per import root.** Module names are computed per import root — a file carries one name per root containing it — and classification is parameterized by a package layout.
  - `pipeline/gate/venueparity.py`:
    - **The leg does not judge the accounting.** The register's rows and the venue guard's probes judge what the parity accounting says; this leg requires only that the accounting exists in the same change as the surface change.
    - **Register and guard cannot drift.** The register declares the surface set (surface_files, venue-relative) and the venue guard pins that set against the tree.
    - **Change-set form.** The judged set is the tree's diff against HEAD plus untracked files; on a clean tree (the gate-job clone form, where the tree is the landed candidate) it is HEAD's own commit diff.
  - `pipeline/gate/venvbuild.py`:
    - **Per-package config.** VenvConfig carries root, venv_dir, python_spec (the fleet's one pinned interpreter, 3.12), requirements (or None), and fallback.
    - **Fallback is declared, never repaired in place.** When uv is absent and the config declares fallback, the builder uses python3 -m venv and pip; otherwise a missing uv is a launch-path error, reported, never repaired in place.
    - **uv is resolved by path, never a bare name.** PATH first, then the per-user install locations (the astral installer's .local/bin, the cargo home's bin), so no single machine's uv location is hardcoded.
  - `pipeline/gate/writeruniqueness.py`:
    - **Guards the write graph.** Not gate.isolation (the test-isolation state hash) and not gate.importisolation (the import graph between surfaces): this leg guards where state bytes are allowed to be produced. The writer module itself (pipeline/platform/writer.py) is the one home and is never scanned.
    - **The staged protocol is the invariant.** Stage to a fresh sibling, flush + fsync, read back and compare, rename over, directory fsync: a denial or failure at any stage must leave the target byte-identical. The standing EXCEPTIONS entries are the stores' documented standalone fallbacks: seams that delegate to the platform writer where the pipeline tree exists and perform the same protocol inline where a package runs outside it; there, the protocol, not the module, is the invariant.
    - **State-shaped targets.** A path segment named var or state in any literal of the target expression (the packages' runtime state homes), a literal ending in .jsonl (the append-only store logs), or a reference to a state constant (STATE, STATE_DIR, STATE_FILE, STORE_FILE, LEDGER_FILE, or any STATE_* name). A target that is a bare name resolves one level through a simple assignment in the same scope.
    - **Staging is never a truncate-write.** A write whose target is renamed over another path in the same scope, or visibly derived as a temp (a tempfile origin, or a .tmp / tmp- / .staging- / sched-tmp marker in its literals), is staging-shaped; the staged-write check judges it.
    - **Staged-write verdicts.** A scope that both writes a target and renames that same target over another path re-implements the protocol outside the writer: with an fsync in the scope it is duplicate-staged-write; without one, partial-staged-write, the weaker and worse form.
    - **Declared seams cut both ways.** A declared file's findings are reported as notes with their reason and never fail the leg; reliance without declaration is an ordinary finding, and a declaration whose file carries no matching pattern is itself a finding (stale-exception). An entry for a file outside the scanned package is not judged by that run.
    - **Findings name file + kind, never content.**
    - **Direct forms only.** The scan is AST-level over direct forms: a write mediated through a variable assigned in one scope and written in another, a mode held in a variable, or a staging split across functions is a flow pass's business, not this leg's. State-shapedness is judged from the target expression's own literals and names; a state path computed opaquely (a caller-supplied argument, a config value) is not visible to the leg, and the stores' seams are pinned separately by the platform suite's writer census. A file that does not parse yields no findings here; it fails the legs that compile it.

- **Leg kinds are the runner's dispatch.** Per-package
  kinds (linecap, portability, importisolation,
  writeruniqueness, dateuniqueness, livingdates,
  proselength, envseam, command, unittest,
  isolation-unittest, pytest, ruff-format, ruff-lint,
  scanners, frontend) run in the gated package's
  context; the repo kinds (foldercensus,
  rootportability, repolinecap, repowriteruniqueness,
  repoargvidioms, repoimportisolation, reposcanners)
  are declared once here and executed once per run by
  the root check over the whole tracked tree, with
  run_package recording them as skipped. livingdates,
  proselength, and envseam are repo-scoped in the same
  way: declared once here, dispatched from the repo
  root.
- **Prose caps are the starter's values.**
  `proselength.py` ports the starter prose_length
  scanner: module docstring 4, def/class 3, comment
  block 3; tests 3/2/2; script head 4, block 3, run 3,
  tests 3/2/2. A module docstring that is a CLI's usage
  text is exempt by the component's EXEMPT register
  (check.py). Over-cap prose standing in the tree is
  recorded in `prose-baseline.json` at its measured
  face: a registered kind may not grow, and any face
  change (growth, shrink, cure) is a finding until the
  register is restated in the same change
  (`--emit-register`), so the register is the burn-down
  worklist and only shrinks honestly.
- **The env seam has one home per package.**
  `envseam.py` fails any environment access
  (os.environ, os.getenv, from-os imports) in tracked
  production Python outside the env homes the gate.json
  declaration records: one `env.py` per package tree
  (attention's home is its standing `settings.py`),
  each carrying the same verb surface (get, require,
  has, mapping, put, unset, pop, setdefault, update).
  Remote-executed venue payloads (the colab snippets
  and jobs trees) are excepted in the declaration:
  they ship without the repo tree and the home cannot
  ride them.
- **Portability findings withhold content.** Findings
  name rule, path, and line, never matched text. The
  denylist resolves env-first (STARTER_DENYLIST_FILE),
  else the repo's one home; a set-but-unreadable ground
  reports a NOTICE and never falls through, and the
  repo layer beside the ground unions on read. Under
  a "required" declaration an unprovisioned denylist
  is a leg error, never a skip. Exception directives
  live only in EXCEPTION_FILES, exempt one exact
  string in one file, and never apply to the denylist.
- **The pytest leg pins basetemp.** When the caller's
  TMPDIR is unset or /tmp-rooted, the pytest child's
  basetemp is pinned to the package's var scratch; any
  other caller TMPDIR is respected. Worker counts are
  derived (env override, leg, package, machine
  default), never a bare constant at a call site.

## Deliberate gaps

- The prose register stands at most of the tree: the
  guard prevents growth and new over-cap prose, and
  the register's rows burn down package by package
  (the gate package's production modules are cured;
  its test modules and the other packages stand
  registered at their measured faces).
- The env seam's population is tracked `.py` files:
  the extensionless Python entry points under
  pipeline/scheduling/bin and pipeline/venue/bin are
  not yet covered, and test files are out of scope by
  design (tests configure the process they exercise).
- Two of attention's original gate legs remain
  open as named findings, not exemptions: the ruff
  format/lint legs (no interpreter in the deployment
  carries ruff, so a declaration would run red on every
  tree) and the scanner-runner leg (attention's scanner
  suite was never ported into this tree; its surviving
  substance is the linecap/portability/pathdiscipline
  components themselves). Attention's other legs ride as
  declarations over the migrated store's home
  (`pipeline/registry`, the attention package): the
  portability component leg and the
  suite in its isolation-wrapped form over the live
  state home (`var/`).
- The runner's `colab-check` venue funnel is not a
  declaration: the venue tree carries no gate.json, and
  venue gates run as runner jobs over the tree.
- The lineage graph is rebuilt in memory per run (under a
  second at this repo's scale); the source mechanism's
  on-disk cache is not carried.
