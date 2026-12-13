"""Harness bindings: the capability vocabulary and per-harness bindings.

Pure loaders and validators over ``harness/capabilities.json`` and
``harness/<id>/binding.json``; callers pass the repo root.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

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
PREFIX_TAIL = r"[a-z][a-z0-9_]*"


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
    if not isinstance(data, dict) or not isinstance(data.get("capabilities"), dict):
        raise BindingError(f"{VOCABULARY_FILE}: expected a capabilities object")
    return data


def binding_paths(root: Path) -> list[Path]:
    """Every ``harness/<id>/binding.json``, sorted by directory name."""
    base = root / HARNESS_DIR
    if not base.is_dir():
        return []
    return sorted(path for path in base.glob(f"*/{BINDING_FILE}") if path.is_file())


def load_binding(path: Path) -> dict:
    """One binding document; ``BindingError`` when unreadable."""
    data = _read_json(path)
    if not isinstance(data, dict):
        raise BindingError(f"{path.parent.name}/{BINDING_FILE}: expected an object")
    return data


def load_bindings(root: Path) -> list[dict]:
    """Every binding that reads as a JSON object; unreadable ones are skipped."""
    bindings: list[dict] = []
    for path in binding_paths(root):
        try:
            bindings.append(load_binding(path))
        except BindingError:
            continue
    return bindings


def _string_list(value: object) -> bool:
    return isinstance(value, list) and all(
        isinstance(item, str) and item for item in value
    )


def _nonempty(entry: dict, key: str) -> bool:
    return isinstance(entry.get(key), str) and bool(entry[key])


def _entry_problems(cap_id: str, entry: object, forms: list[str]) -> list[str]:
    if not isinstance(entry, dict):
        return [f"{cap_id}: entry must be an object"]
    unknown = sorted(set(entry) - ENTRY_KEYS)
    problems = [f"{cap_id}: unknown key {key}" for key in unknown]
    form = entry.get("form")
    if form not in forms:
        problems.append(f"{cap_id}: form must be one of {', '.join(forms)}")
        return problems
    field = FORM_FIELDS.get(form)
    if field and not _nonempty(entry, field):
        problems.append(f"{cap_id}: a {form} entry requires {field}")
    if form == "none" and not _nonempty(entry, "fallback"):
        problems.append(f"{cap_id}: a none entry requires a fallback")
    return problems


def validate_binding(binding: dict, vocabulary: dict) -> list[str]:
    """Problems with one binding against the vocabulary; empty when valid."""
    capabilities = vocabulary["capabilities"]
    forms = list(vocabulary.get("forms", ()))
    problems = [f"unknown key {key}" for key in sorted(set(binding) - BINDING_KEYS)]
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
            problems.append(f"{cap_id}: required capability has no entry")
    for key in ("flag_tokens", "tool_prefixes", "connectors"):
        if key in binding and not _string_list(binding[key]):
            problems.append(f"{key} must be a list of non-empty strings")
    if binding.get("skill_format") not in SKILL_FORMATS:
        problems.append(f"skill_format must be one of {', '.join(SKILL_FORMATS)}")
    return problems


def token_patterns(bindings: list[dict]) -> list[re.Pattern[str]]:
    """Patterns for every flag token and tool prefix the bindings declare."""
    patterns: list[re.Pattern[str]] = []
    for binding in bindings:
        tokens = binding.get("flag_tokens")
        prefixes = binding.get("tool_prefixes")
        for token in tokens if _string_list(tokens) else ():
            body = re.escape(token)
            patterns.append(re.compile(r"(?<![\w/])" + body + r"(?![\w])"))
        for prefix in prefixes if _string_list(prefixes) else ():
            patterns.append(re.compile(r"\b" + re.escape(prefix) + PREFIX_TAIL))
    return patterns
