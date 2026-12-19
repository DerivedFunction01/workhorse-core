#!/usr/bin/env python3
"""Generate the cross-registry index of live recurring jobs.

One index over the three registries that hold a deployment's
recurring machinery: the agent cron registry (read from its
definition copies under the workspace cron.d, goals, and
system-cron.d trees), the workhorse scheduler's YAML registry
(pipeline/scheduling/jobs/), and the hook registry
(the hook definitions directory). The index is derived at
generation time
from those sources and nothing else, so it cannot rot against
the registries it lists: re-run this script and the index is
re-derived whole.

Per job the index names: the job, the registry it lives in, its
cadence or trigger, and a pointer to its spec of record. Where
no spec exists beyond the live definition, the row says so
plainly.

Deployment-specific surfaces (an external spec docs set, the
disposition record for non-live items) are named in an
untracked config beside the output, never in this script:

    pipeline/scheduling/state/cross-registry-index.config.json
    {"spec_docs": "<path to the spec docs set>",
     "dispositions": "<path to the disposition record>"}

Both keys are optional; without them the index simply carries
no pointer of that kind. Non-live items (disabled hooks,
deleted crons, archived cron copies) are not indexed here.

The generated index is deployment state and stands untracked
with the output; this script is the generic machinery.
Standard library only.

Usage:
    python3 ops/cross_registry_index.py [--out PATH]

Default output: pipeline/scheduling/state/cross-registry-index.md
"""

from __future__ import annotations

import argparse
import glob
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

OPS_DIR = Path(__file__).resolve().parent
SCHED_DIR = OPS_DIR.parent
STATE_DIR = SCHED_DIR / "state"
WORKSPACE = SCHED_DIR.parents[2]
BODIES_DIR = SCHED_DIR / "bodies"
CONFIG_PATH = STATE_DIR / "cross-registry-index.config.json"


def _config() -> dict:
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _scalar(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
        return raw[1:-1]
    return raw


def _frontmatter(path: Path) -> dict | None:
    """Parse the simple frontmatter subset the cron copies use:
    top-level scalars plus one nested block (schedule)."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end < 0:
        return None
    data: dict = {}
    block: str | None = None
    for line in text[3:end].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if indent == 0:
            block = None
            key, _, val = line.partition(":")
            key = key.strip()
            if val.strip():
                data[key] = _scalar(val)
            else:
                data[key] = {}
                block = key
        elif block is not None and isinstance(data.get(block), dict):
            key, _, val = line.strip().partition(":")
            if val.strip():
                data[block][key.strip()] = _scalar(val)
    return data or None


def _cron_cadence(fm: dict) -> str:
    sched = fm.get("schedule") or {}
    kind = sched.get("kind", "?")
    if kind == "interval":
        return f"interval {sched.get('every', '?')}"
    if kind == "daily":
        return f"daily {sched.get('time', '')}".strip()
    if kind == "weekly":
        return f"weekly {sched.get('time', '')}".strip()
    if kind == "monthly":
        return f"monthly {sched.get('time', '')}".strip()
    if kind == "runonce":
        return f"runonce {sched.get('at', '')}".strip()
    return str(kind)


def _external_cron_spec(config: dict) -> str | None:
    """The cron spec in the external spec docs set named by the
    deployment config, once one lands there."""
    docs = config.get("spec_docs")
    if not docs:
        return None
    docs_dir = Path(docs).expanduser()
    if not docs_dir.is_dir():
        return None
    for doc in sorted(docs_dir.glob("*.md")):
        if "cron" in doc.name.lower():
            return f"spec docs set: {doc.name}"
    return None


def cron_rows(config: dict) -> list[dict]:
    files: list[Path] = []
    for base in (WORKSPACE / "cron.d", WORKSPACE / "system-cron.d"):
        if base.is_dir():
            files += [
                p
                for p in base.rglob("*.md")
                if "_archive" not in p.parts and "_invalid" not in p.parts
            ]
    files += [
        Path(p)
        for p in glob.glob(
            str(WORKSPACE / "goals" / "*" / "crons" / "**" / "*.md"),
            recursive=True,
        )
    ]
    external = _external_cron_spec(config)
    rows = []
    for path in sorted(set(files)):
        fm = _frontmatter(path)
        if not fm or str(fm.get("enabled", "")).lower() != "true":
            continue
        # One-shot copies keep enabled: true after firing; a runonce
        # is not a recurring job and is outside this index's subject.
        if (fm.get("schedule") or {}).get("kind") == "runonce":
            continue
        job_id = fm.get("id") or path.stem
        rel = "~/" + str(path.relative_to(WORKSPACE.parent))
        if "system-cron.d" in path.parts:
            spec = "runtime-managed platform job; no authored spec"
            registry = "agent crons (system)"
        else:
            parts = [f"cron body: {rel}"]
            if (BODIES_DIR / f"{job_id}.md").exists():
                parts.append(
                    f"bodies copy: pipeline/scheduling/bodies/{job_id}.md"
                    " (divergence not measured by this index)"
                )
            if external:
                parts.append(external)
            else:
                parts.append("no spec beyond the cron body")
            spec = "; ".join(parts)
            registry = "agent crons"
        rows.append(
            {
                "name": job_id,
                "registry": registry,
                "cadence": _cron_cadence(fm),
                "spec": spec,
            }
        )
    return rows


def _job_fields(text: str) -> dict:
    """Extract the index's fields from a scheduler job YAML by
    indentation: top-level id/status, the cadence block's
    type/every, and any bodies/ references in the raw text."""
    fields: dict = {}
    block: str | None = None
    for line in text.splitlines():
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        stripped = line.strip()
        if indent == 0:
            block = None
            key, _, val = stripped.partition(":")
            if key.strip() in ("id", "status") and val.strip():
                fields[key.strip()] = _scalar(val)
            elif not val.strip():
                block = key.strip()
        elif block == "cadence" and indent <= 4:
            key, _, val = stripped.partition(":")
            if key.strip() in ("type", "every") and val.strip():
                fields[f"cadence_{key.strip()}"] = _scalar(val)
    fields["bodies"] = sorted(set(re.findall(r"bodies/[\w.\-]+", text)))
    return fields


def scheduler_rows() -> list[dict]:
    rows = []
    for path in sorted((SCHED_DIR / "jobs").glob("*.yaml")):
        fields = _job_fields(path.read_text(encoding="utf-8"))
        if fields.get("status") != "active":
            continue
        if fields.get("cadence_type") == "interval":
            cadence = f"interval {fields.get('cadence_every', '?')}"
        else:
            cadence = fields.get("cadence_type", "?")
        spec = f"jobs/{path.name} (the YAML entry is the spec of record)"
        if fields["bodies"]:
            spec += "; body file " + ", ".join(fields["bodies"])
        rows.append(
            {
                "name": fields.get("id") or path.stem,
                "registry": "scheduler jobs",
                "cadence": cadence,
                "spec": spec,
            }
        )
    return rows


def hook_rows() -> list[dict]:
    rows = []
    defs = Path.home() / "hooks" / "definitions"
    for path in sorted(defs.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if not data.get("enabled"):
            continue
        rows.append(
            {
                "name": data.get("id") or path.stem,
                "registry": "hooks",
                "cadence": f"poll {data.get('poll_interval_secs', '?')}s",
                "spec": (
                    f"hook script only: {data.get('script_path', '?')}"
                    " (no spec beyond the live definition)"
                ),
            }
        )
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--out",
        default=str(STATE_DIR / "cross-registry-index.md"),
        help="output path (default: pipeline/scheduling/state/cross-registry-index.md)",
    )
    args = ap.parse_args()

    config = _config()
    sections = [
        ("Agent crons", cron_rows(config)),
        ("Workhorse scheduler jobs", scheduler_rows()),
        ("Event hooks (enabled)", hook_rows()),
    ]
    total = sum(len(rows) for _, rows in sections)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    lines = [
        "# Cross-Registry Index — Live Recurring Jobs",
        "",
        "Generated by `pipeline/scheduling/ops/cross_registry_index.py`; "
        "do not hand-edit. Regenerate with:",
        "",
        "    python3 pipeline/scheduling/ops/cross_registry_index.py",
        "",
        f"Generated at: {now}. Live jobs indexed: {total}.",
        "",
        "Sources, read at generation time: the agent cron registry's "
        "definition copies (workspace cron.d, goals/*/crons, "
        "system-cron.d), the scheduler YAML registry "
        "(pipeline/scheduling/jobs/), and the hook registry "
        "(the hook definitions directory). Runtime-managed system crons "
        "(the feed pulses and the profile-image job) are not "
        "indexed: their definition copies are not materialized "
        "in this workspace and they carry no authored spec. "
        "Disabled hooks, deleted crons, and archived cron copies "
        "are not live and are not indexed here"
        + (
            f"; their dispositions stand in {config['dispositions']}."
            if config.get("dispositions")
            else "."
        ),
        "",
    ]
    for title, rows in sections:
        lines.append(f"## {title} ({len(rows)})")
        lines.append("")
        for row in rows:
            lines.append(f"- **{row['name']}**")
            lines.append(f"  Registry: {row['registry']}")
            lines.append(f"  Cadence: {row['cadence']}")
            lines.append(f"  Spec of record: {row['spec']}")
        lines.append("")
    out = Path(args.out)
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {out} ({total} live jobs)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
