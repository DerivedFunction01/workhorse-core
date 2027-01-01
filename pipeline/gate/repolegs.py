"""Repo-scoped gate legs: the line cap, writer uniqueness,
import isolation, and scanner runners in their repo forms,
plus the folder census — each runs over the whole tracked
tree by default, from the gate package's declarations.
"""

from __future__ import annotations

from pathlib import Path

from . import argvidioms, contracttokens, fixturebudget, fixturehome, foldercensus, foreigncensus, importisolation, jobregistry, venueparity
from . import linecap, perfshapes, registerrequired, staticlegs, writeruniqueness
from .runner import LegOutcome, Package, census_config, load_families


def linecap_config(packages: list[Package]) -> tuple[int, int]:
    """(cap, band) from the composed gate's repolinecap
    leg declaration; the component defaults otherwise.
    Coverage is the whole tracked tree, never declared."""
    for pkg in packages:
        for leg in pkg.decl.get("legs", []):
            if leg.get("leg") == "repolinecap":
                return (int(leg.get("cap", linecap.DEFAULT_CAP)),
                        int(leg.get("band", linecap.DEFAULT_BAND)))
    return linecap.DEFAULT_CAP, linecap.DEFAULT_BAND


def run_repo_linecap(repo_root: Path,
                     packages: list[Package]) -> LegOutcome:
    """The repo-scoped line-cap leg: fails on a tracked
    code file over the cap, or a band file grown past
    its committed count."""
    cap, band = linecap_config(packages)
    result = linecap.scan_repo(repo_root, cap, band)
    print(f"== repo line cap (tracked code files; cap {cap}, "
          f"band {band})")
    for line in linecap.render(result, cap, band):
        print(line)
    ok = not result.findings and not result.growth
    return LegOutcome(
        name="repo line cap", ok=ok, code=0 if ok else 1)


def repo_leg_config(packages: list[Package], kind: str) -> dict:
    """The gate package's repo leg declaration of the
    given kind, or {} — exceptions and values live
    there as data; coverage is never declared."""
    for pkg in packages:
        for leg in pkg.decl.get("legs", []):
            if leg.get("leg") == kind:
                return leg
    return {}


def run_repo_writeruniqueness(repo_root: Path,
                              packages: list[Package]) -> LegOutcome:
    """The repo-scoped writer-uniqueness leg over every
    tracked Python source; fails on an undeclared bypass
    of the unified writer or a stale recorded exception."""
    exceptions = repo_leg_config(
        packages, "repowriteruniqueness").get("exceptions", [])
    rows, failures, scanned = writeruniqueness.scan(
        repo_root, repo_root, exceptions, tracked=True)
    for line in writeruniqueness.render(rows, failures, scanned):
        print(line)
    return LegOutcome(
        name="repo writer uniqueness", ok=not failures,
        code=0 if not failures else 1)


def run_repo_perfshapes(repo_root: Path,
                        packages: list[Package]) -> LegOutcome:
    """The repo-scoped perf-shapes leg over every tracked
    source; fails on a convicted shape outside its
    recorded exceptions, or a stale declaration."""
    config = repo_leg_config(packages, "repoperfshapes")
    exceptions = config.get("exceptions", [])
    priced = config.get("priced_exceptions", [])
    rows, failures, scanned = perfshapes.scan(
        repo_root, repo_root, exceptions, priced, tracked=True)
    for line in perfshapes.render(
            rows, failures, scanned, exceptions, priced):
        print(line)
    return LegOutcome(
        name="repo perf shapes", ok=not failures,
        code=0 if not failures else 1)


def run_repo_fixturehome(repo_root: Path,
                         packages: list[Package]) -> LegOutcome:
    """The repo-scoped fixture-home leg over every tracked test
    source; fails on a fixture created outside the unified home
    (pipeline/testsupport.py) or a stale recorded exception."""
    exceptions = repo_leg_config(
        packages, "repofixturehome").get("exceptions", [])
    rows, failures, scanned = fixturehome.scan(
        repo_root, repo_root, exceptions, tracked=True)
    for line in fixturehome.render(rows, failures, scanned):
        print(line)
    return LegOutcome(
        name="repo fixture home", ok=not failures,
        code=0 if not failures else 1)


def run_repo_fixturebudget(repo_root: Path,
                           packages: list[Package]) -> LegOutcome:
    """The repo-scoped fixture-budget leg: the fixture population
    against its recorded manifest face; fails on growth past it —
    a new or grown fixture file, or a reasonless manifest."""
    rows, failures, scanned = fixturebudget.scan(
        repo_root, repo_root)
    for line in fixturebudget.render(rows, failures, scanned):
        print(line)
    return LegOutcome(
        name="repo fixture budget", ok=not failures,
        code=0 if not failures else 1)


def run_repo_jobregistry(repo_root: Path,
                         packages: list[Package]) -> LegOutcome:
    """The repo-scoped job-registry leg: the venue job
    population against its recorded registry; fails on
    an unrecorded job folder or a reasonless registry."""
    rows, failures, scanned = jobregistry.scan(
        repo_root, repo_root)
    for line in jobregistry.render(rows, failures, scanned):
        print(line)
    return LegOutcome(
        name="repo job registry", ok=not failures,
        code=0 if not failures else 1)


def run_repo_foreigncensus(repo_root: Path,
                           packages: list[Package]) -> LegOutcome:
    """The repo-scoped foreign-census leg: the denylist over
    commit messages over HEAD's history; fails on a literal in
    a message, and errors when no denylist is provisioned."""
    rows, failures, scanned = foreigncensus.scan(
        repo_root, repo_root)
    for line in foreigncensus.render(
            rows, failures, scanned):
        print(line)
    return LegOutcome(
        name="repo foreign census", ok=not failures,
        code=0 if not failures else 1)


def run_repo_contracttokens(repo_root: Path,
                            packages: list[Package]) -> LegOutcome:
    """The repo-scoped contract-token leg: the provisioned
    programme contract tokens over tracked code; fails on a
    registered token standing in a tracked file, and errors
    when no token plant is provisioned."""
    rows, failures, scanned = contracttokens.scan(
        repo_root, repo_root)
    for line in contracttokens.render(
            rows, failures, scanned):
        print(line)
    return LegOutcome(
        name="repo contract tokens", ok=not failures,
        code=0 if not failures else 1)


def run_repo_venueparitydiff(repo_root: Path,
                             packages: list[Package]) -> LegOutcome:
    """The repo-scoped venue-parity diff leg: a change
    touching a registered venue-kind surface file must
    carry the parity register in the same change."""
    rows, failures, scanned = venueparity.scan(
        repo_root, repo_root, [])
    for line in venueparity.render(rows, failures, scanned):
        print(line)
    return LegOutcome(
        name="repo venue parity diff", ok=not failures,
        code=0 if not failures else 1)


def run_repo_argvidioms(repo_root: Path,
                        packages: list[Package]) -> LegOutcome:
    """The repo-scoped argv-idioms leg over every tracked source;
    fails on a hand-rolled argument-parsing idiom outside the
    unified argv implementations, or a stale recorded exception."""
    exceptions = repo_leg_config(
        packages, "repoargvidioms").get("exceptions", [])
    rows, failures, scanned = argvidioms.scan(
        repo_root, repo_root, exceptions, tracked=True)
    for line in argvidioms.render(rows, failures, scanned):
        print(line)
    return LegOutcome(
        name="repo argv idioms", ok=not failures,
        code=0 if not failures else 1)


def run_repo_importisolation(repo_root: Path,
                             packages: list[Package]) -> LegOutcome:
    """The repo-scoped import-isolation leg, run for every composed
    pipeline package automatically; fails on an undeclared sibling
    import or a stale recorded exception."""
    composed = [pkg for pkg in packages
                if pkg.source.name == "gate.json"]
    names = [pkg.name for pkg in composed]
    exceptions = repo_leg_config(
        packages, "repoimportisolation").get("exceptions", [])
    code = 0
    total = 0
    for pkg in composed:
        siblings = [name for name in names if name != pkg.name]
        prefix = pkg.root.relative_to(repo_root).as_posix() + "/"
        pkg_exceptions = [
            {**decl, "path": decl["path"][len(prefix):]}
            for decl in exceptions
            if decl.get("path", "").startswith(prefix)
        ]
        findings, scanned = importisolation.scan(
            pkg.root, repo_root, siblings,
            exceptions=pkg_exceptions)
        total += scanned
        if findings or getattr(findings, "notes", ()):
            for line in importisolation.render(findings, scanned):
                print(line)
        if findings:
            code = 1
    print(f"import-isolation: repo population {len(composed)} "
          f"packages, {total} files scanned")
    return LegOutcome(
        name="repo import isolation", ok=code == 0, code=code)


def run_repo_scanners(repo_root: Path,
                      packages: list[Package]) -> LegOutcome:
    """The repo-scoped scanner-runner leg: every pipeline package
    carrying a scanners.py module is run; the population is printed
    either way, so an empty one is a stated fact, not a silent skip."""
    discovered = [
        pkg for pkg in packages
        if pkg.source.name == "gate.json"
        and (pkg.root / "scanners.py").is_file()
    ]
    code = 0
    for pkg in discovered:
        print(f"-- scanner runner discovered: {pkg.name} "
              f"(scanners.py)")
        rc = staticlegs.scanners(
            str(pkg.root), "scanners", python=pkg.python())
        if rc != 0:
            code = 1
    print(f"repo-scanners: {len(discovered)} scanner runner(s) "
          f"discovered"
          + (": " + ", ".join(pkg.name for pkg in discovered)
             if discovered else ""))
    return LegOutcome(
        name="repo scanner runners", ok=code == 0, code=code)


def run_repo_registerrequired(repo_root: Path,
                              packages: list[Package]) -> LegOutcome:
    """The repo-scoped register-required leg: the tracked jobs
    surface matches its register exactly, every owner stands in
    the closed system set; write surfaces carry ignore coverage."""
    rows, failures, scanned = registerrequired.scan(repo_root)
    print("== repo register-required (tracked register "
          "match + write-surface ignore coverage)")
    for line in registerrequired.render(rows, failures, scanned):
        print(line)
    return LegOutcome(
        name="repo register-required", ok=not failures,
        code=0 if not failures else 1)


def run_folder_census(repo_root: Path,
                      packages: list[Package]) -> LegOutcome:
    """The repo-scoped census leg: prints on every run;
    fails on an undeclared folder at or over the fail
    threshold."""
    warn, fail = census_config(packages)
    rows, failures = foldercensus.scan(
        repo_root, load_families(packages), warn, fail)
    for line in foldercensus.render(rows, failures, warn, fail):
        print(line)
    return LegOutcome(
        name="folder census", ok=not failures,
        code=0 if not failures else 1)
