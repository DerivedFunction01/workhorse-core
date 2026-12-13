#!/usr/bin/env python3
"""Install the repo's skills in one harness's skill format.

Usage: python3 tools/install_skills.py --harness <id> [--dest <dir>]
Default destination: pipeline/platform/var/harness/<id>/skills;
a repo path outside pipeline/platform/var/ is refused.
Skills under harness/<id>/skills/ install alongside the repo's,
in the same format.

The binding load and validation below are this repo's carry
of the spec repo's harness-bindings rules (the vocabulary is
harness/capabilities.json; a binding is harness/<id>/
binding.json), kept self-contained so the keeper bootstrap
can run the tool on any host that carries this repo alone.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

HARNESS_DIR = "harness"
VOCABULARY_FILE = "capabilities.json"
BINDING_FILE = "binding.json"

SKILL_FORMATS = ("manifest", "frontmatter")
BINDING_KEYS = {
    "id",
    "display",
    "version",
    "capabilities",
    "flag_tokens",
    "tool_prefixes",
    "skill_format",
    "connectors",
}
ENTRY_KEYS = {"form", "name", "text", "fallback"}
FORM_FIELDS = {"tool": "name", "markup": "text", "convention": "text"}

SKILLS_DIR = REPO_ROOT / "skills"
UNTRACKED_DIR = REPO_ROOT / "pipeline" / "platform" / "var"
SKIP_PARTS = {"__pycache__"}
FRONTMATTER_KEYS = ("name", "description")


class BindingError(ValueError):
    """A vocabulary or binding file that cannot be read as JSON."""


def _read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BindingError(f"{path.name}: {exc}") from exc


def load_vocabulary(root: Path) -> dict:
    """The vocabulary document; ``BindingError`` when unreadable."""
    data = _read_json(root / HARNESS_DIR / VOCABULARY_FILE)
    if not isinstance(data, dict) or not isinstance(
            data.get("capabilities"), dict):
        raise BindingError(
            f"{VOCABULARY_FILE}: expected a capabilities object")
    return data


def load_binding(path: Path) -> dict:
    """One binding document; ``BindingError`` when unreadable."""
    data = _read_json(path)
    if not isinstance(data, dict):
        raise BindingError(
            f"{path.parent.name}/{BINDING_FILE}: expected an object")
    return data


def _string_list(value: object) -> bool:
    return isinstance(value, list) and all(
        isinstance(item, str) and item for item in value
    )


def _nonempty(entry: dict, key: str) -> bool:
    return isinstance(entry.get(key), str) and bool(entry[key])


def _entry_problems(cap_id: str, entry: object,
                    forms: list[str]) -> list[str]:
    if not isinstance(entry, dict):
        return [f"{cap_id}: entry must be an object"]
    unknown = sorted(set(entry) - ENTRY_KEYS)
    problems = [f"{cap_id}: unknown key {key}" for key in unknown]
    form = entry.get("form")
    if form not in forms:
        problems.append(
            f"{cap_id}: form must be one of {', '.join(forms)}")
        return problems
    field = FORM_FIELDS.get(form)
    if field and not _nonempty(entry, field):
        problems.append(f"{cap_id}: a {form} entry requires {field}")
    if form == "none" and not _nonempty(entry, "fallback"):
        problems.append(f"{cap_id}: a none entry requires a fallback")
    return problems


def validate_binding(binding: dict, vocabulary: dict) -> list[str]:
    """Problems with one binding against the vocabulary;
    empty when valid."""
    capabilities = vocabulary["capabilities"]
    forms = list(vocabulary.get("forms", ()))
    problems = [f"unknown key {key}"
                for key in sorted(set(binding) - BINDING_KEYS)]
    for key in ("id", "display"):
        if not _nonempty(binding, key):
            problems.append(f"{key} is required")
    entries = binding.get("capabilities")
    if not isinstance(entries, dict):
        return [*problems, "capabilities must be an object"]
    for cap_id, entry in entries.items():
        if cap_id not in capabilities:
            problems.append(f"{cap_id}: not in the vocabulary")
            continue
        problems.extend(_entry_problems(cap_id, entry, forms))
    for cap_id, spec in capabilities.items():
        if spec.get("required") and cap_id not in entries:
            problems.append(
                f"{cap_id}: required capability has no entry")
    for key in ("flag_tokens", "tool_prefixes", "connectors"):
        if key in binding and not _string_list(binding[key]):
            problems.append(
                f"{key} must be a list of non-empty strings")
    if binding.get("skill_format") not in SKILL_FORMATS:
        problems.append(
            f"skill_format must be one of {', '.join(SKILL_FORMATS)}")
    return problems


def parse_manifest(text: str) -> dict[str, str]:
    """Flat ``key: value`` pairs of a skill.yaml; quoted scalars unquoted."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#") \
                or ":" not in line:
            continue
        key, _, raw = line.partition(":")
        raw = raw.strip()
        if raw.startswith('"') and raw.endswith('"') and len(raw) > 1:
            raw = json.loads(raw)
        elif raw.startswith("'") and raw.endswith("'") and len(raw) > 1:
            raw = raw[1:-1].replace("''", "'")
        values[key.strip()] = raw
    return values


def frontmatter(manifest: dict[str, str]) -> str:
    lines = ["---"]
    lines.extend(f"{key}: {json.dumps(manifest[key])}"
                 for key in FRONTMATTER_KEYS)
    lines.append("---")
    return "\n".join(lines) + "\n"


def _files(skill: Path) -> list[Path]:
    return sorted(
        path
        for path in skill.rglob("*")
        if path.is_file()
        and not SKIP_PARTS & set(path.relative_to(skill).parts)
    )


def install_skill(skill: Path, target: Path, skill_format: str) -> None:
    manifest_path = skill / "skill.yaml"
    for path in _files(skill):
        relpath = path.relative_to(skill)
        dest = target / relpath
        if skill_format == "frontmatter" \
                and relpath.as_posix() == "skill.yaml":
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        if skill_format == "frontmatter" \
                and relpath.as_posix() == "SKILL.md":
            manifest = parse_manifest(
                manifest_path.read_text(encoding="utf-8"))
            body = path.read_text(encoding="utf-8")
            dest.write_text(frontmatter(manifest) + body,
                            encoding="utf-8")
        else:
            shutil.copyfile(path, dest)


def _refused(dest: Path) -> bool:
    inside_repo = dest == REPO_ROOT or REPO_ROOT in dest.parents
    inside_untracked = dest == UNTRACKED_DIR \
        or UNTRACKED_DIR in dest.parents
    return inside_repo and not inside_untracked


def _args(argv: list[str]) -> tuple[str, Path] | None:
    if len(argv) not in (2, 4) or argv[0] != "--harness":
        return None
    harness = argv[1]
    if len(argv) == 4:
        if argv[2] != "--dest":
            return None
        return harness, Path(argv[3]).resolve()
    return harness, UNTRACKED_DIR / HARNESS_DIR / harness / "skills"


def main(argv: list[str]) -> int:
    parsed = _args(argv)
    if parsed is None:
        print(__doc__)
        return 2
    harness, dest = parsed
    if _refused(dest):
        print(f"refused: {dest} is inside the repo outside "
              f"pipeline/platform/var/")
        return 2
    try:
        binding = load_binding(
            REPO_ROOT / HARNESS_DIR / harness / BINDING_FILE)
        problems = validate_binding(
            binding, load_vocabulary(REPO_ROOT))
    except BindingError as exc:
        problems = [str(exc)]
    if problems:
        for problem in problems:
            print(f"invalid binding {harness}: {problem}")
        return 1
    harness_skills_dir = REPO_ROOT / HARNESS_DIR / harness / "skills"
    skills = sorted(path.parent for path in SKILLS_DIR.glob("*/SKILL.md"))
    skills += sorted(
        path.parent for path in harness_skills_dir.glob("*/SKILL.md"))
    for skill in skills:
        install_skill(skill, dest / skill.name, binding["skill_format"])
        print(f"installed {skill.name}")
    print(f"{len(skills)} skill(s) installed to {dest} "
          f"({binding['skill_format']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
