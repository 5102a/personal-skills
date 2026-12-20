#!/usr/bin/env python3
"""Offline experience admission and routing kernel for the skills mainline.

The tool operates only on explicit manifests, store files and output folders.
It never scans real user directories, never opens network connections and
never installs skills. See docs/skills-learn.md for the documented contract.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import runpy
import sys
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
CREATOR_SCRIPTS = ROOT / "skills" / "meta" / "custom-skill-creator" / "scripts"
EVIDENCE_SCRIPT = ROOT / "skills" / "meta" / "skill-evaluator" / "scripts" / "evidence.py"

if str(CREATOR_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(CREATOR_SCRIPTS))
from validate_skill import is_draft, parse_frontmatter, validate_name

SCHEMA = 1
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
PROJECT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")
SOURCE_KINDS = {"agent_session", "existing_skill", "retrospective", "one_time_instruction"}
MANIFEST_FIELDS = {"schema", "sensitive_markers", "sources"}
SOURCE_FIELDS = {"id", "kind", "agent", "project", "authorized", "file", "skill_dir", "experience"}
RECORD_FIELDS = {
    "problem",
    "use_when",
    "avoid_when",
    "steps",
    "expected_result",
    "verification",
    "attachments",
    "failure_counterexample",
    "success_condition",
    "one_time",
    "occurrences",
    "evidence_conflict",
    "temporary_authorization",
    "scope",
    "project",
    "project_specific",
}
VERIFICATION_FIELDS = {"method", "sample", "authorized"}
TEXT_FIELDS = ("problem", "expected_result", "failure_counterexample", "success_condition")
LIST_FIELDS = ("steps", "attachments", "evidence_conflict")
CONDITION_FIELDS = ("use_when", "avoid_when")
MIN_CONTEXT_VALUE_LENGTH = 3
GENERIC_CONTEXT_VALUES = frozenset(
    {
        "authorized",
        "admission",
        "attachments",
        "avoid_when",
        "classification",
        "clean",
        "config",
        "conditions",
        "data",
        "description",
        "destination",
        "error",
        "evidence_conflict",
        "expected_result",
        "failure_counterexample",
        "false",
        "id",
        "kind",
        "message",
        "method",
        "name",
        "no",
        "none",
        "null",
        "off",
        "ok",
        "on",
        "problem",
        "project",
        "references",
        "result",
        "route",
        "sample",
        "schema",
        "scope",
        "source",
        "sources",
        "status",
        "steps",
        "success_condition",
        "title",
        "true",
        "use_when",
        "verification",
        "yes",
    }
)


class LearnError(Exception):
    """Input or state validation failure (exit code 2)."""


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def pretty_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def configure_standard_streams():
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="strict")
            except (AttributeError, OSError, ValueError):
                pass


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_token(value) -> str:
    return " ".join(str(value).split()).casefold()


def experience_id(identity) -> str:
    return "exp-" + sha256_text(canonical_json(identity))[:16]


def write_text_file(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def unique_json_keys(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise LearnError(f"duplicate JSON key: {key}")
        data[key] = value
    return data


def load_json_file(path: Path, label: str):
    path = Path(path)
    if not path.is_file():
        raise LearnError(f"{label} is missing")
    try:
        if path.stat().st_size > 1024 * 1024:
            raise LearnError(f"{label} exceeds 1 MiB")
        text = path.read_text(encoding="utf-8")
    except LearnError:
        raise
    except (OSError, UnicodeError) as exc:
        raise LearnError(f"cannot read {label}: {exc}") from None
    try:
        return json.loads(text, object_pairs_hook=unique_json_keys)
    except LearnError:
        raise
    except json.JSONDecodeError as exc:
        raise LearnError(f"{label} is not valid JSON: {exc.msg}") from None


def validate_markers(value, label: str):
    if not isinstance(value, list) or any(
        not isinstance(marker, str) or not marker.strip() for marker in value
    ):
        raise LearnError(f"{label} must be a list of non-empty strings")
    return sorted({marker for marker in value}, key=lambda item: (-len(item), item))


def load_markers(path) -> list[str]:
    data = load_json_file(Path(path), "markers file")
    if isinstance(data, list):
        return validate_markers(data, "markers file")
    if isinstance(data, dict) and ("sensitive_markers" in data or "schema" in data):
        return validate_markers(data.get("sensitive_markers", []), "markers file")
    raise LearnError("markers file must be a JSON list or an object with sensitive_markers")


def validate_source_schema(source, index: int) -> None:
    if not isinstance(source, dict):
        raise LearnError(f"source #{index + 1} must be an object")
    unknown = sorted(set(source) - SOURCE_FIELDS)
    if unknown:
        raise LearnError(f"source #{index + 1} has unknown field(s): {', '.join(unknown)}")
    source_id = source.get("id")
    if not isinstance(source_id, str) or not ID_RE.fullmatch(source_id):
        raise LearnError(f"source #{index + 1} id must be a lowercase alias")
    if source.get("kind") not in SOURCE_KINDS:
        raise LearnError(f"source '{source_id}' has unsupported kind")
    if "agent" in source and (
        not isinstance(source["agent"], str) or not ID_RE.fullmatch(source["agent"])
    ):
        raise LearnError(f"source '{source_id}' agent must be a lowercase alias")
    if "project" in source and (
        not isinstance(source["project"], str) or not PROJECT_RE.fullmatch(source["project"])
    ):
        raise LearnError(f"source '{source_id}' project must be a lowercase alias")
    if "authorized" in source and not isinstance(source["authorized"], bool):
        raise LearnError(f"source '{source_id}' authorized must be a boolean")
    if "file" in source and (
        not isinstance(source["file"], str) or not source["file"].strip()
    ):
        raise LearnError(f"source '{source_id}' file must be a non-empty string")
    if "skill_dir" in source and (
        not isinstance(source["skill_dir"], str) or not source["skill_dir"].strip()
    ):
        raise LearnError(f"source '{source_id}' skill_dir must be a non-empty string")
    if "experience" in source and not isinstance(source["experience"], dict):
        raise LearnError(f"source '{source_id}' experience must be an object")


def load_manifest(path) -> tuple[dict, list[str]]:
    manifest_path = Path(path)
    data = load_json_file(manifest_path, "input manifest")
    if not isinstance(data, dict):
        raise LearnError("input manifest must be a JSON object")
    unknown = sorted(set(data) - MANIFEST_FIELDS)
    if unknown:
        raise LearnError(f"input manifest has unknown field(s): {', '.join(unknown)}")
    if type(data.get("schema")) is not int or data["schema"] != SCHEMA:
        raise LearnError("input manifest schema must be 1")
    markers = validate_markers(data.get("sensitive_markers", []), "sensitive_markers")
    sources = data.get("sources")
    if not isinstance(sources, list):
        raise LearnError("input manifest sources must be a list")
    seen = set()
    for index, source in enumerate(sources):
        validate_source_schema(source, index)
        if source["id"] in seen:
            raise LearnError(f"duplicate source id: {source['id']}")
        seen.add(source["id"])
    return data, markers


def resolve_contained(base_dir: Path, relative, label: str) -> Path:
    if not isinstance(relative, str) or not relative.strip():
        raise LearnError(f"{label} is required")
    if "\\" in relative:
        raise LearnError(f"{label} must use forward slashes")
    candidate = Path(relative)
    if candidate.is_absolute() or candidate.drive or ".." in candidate.parts:
        raise LearnError(f"{label} must be a relative path inside the manifest directory")
    base = base_dir.resolve()
    target = (base / candidate).resolve()
    if not target.is_relative_to(base):
        raise LearnError(f"{label} escapes the manifest directory")
    return target


def normalize_verification(value, label: str):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise LearnError(f"{label} must be an object")
    unknown = sorted(set(value) - VERIFICATION_FIELDS)
    if unknown:
        raise LearnError(f"{label} has unknown field(s): {', '.join(unknown)}")
    method = value.get("method", "")
    sample = value.get("sample", "")
    authorized = value.get("authorized", False)
    if not isinstance(method, str) or not isinstance(sample, str):
        raise LearnError(f"{label} method and sample must be strings")
    if not isinstance(authorized, bool):
        raise LearnError(f"{label} authorized must be a boolean")
    return {"method": method.strip(), "sample": sample.strip(), "authorized": authorized}


def normalize_record(raw, label: str, source_project: str | None = None) -> dict:
    if not isinstance(raw, dict):
        raise LearnError(f"{label} must be a JSON object")
    unknown = sorted(set(raw) - RECORD_FIELDS)
    if unknown:
        raise LearnError(f"{label} has unknown field(s): {', '.join(unknown)}")

    def text_field(name: str) -> str:
        value = raw.get(name)
        if value is None:
            return ""
        if not isinstance(value, str):
            raise LearnError(f"{label} field '{name}' must be a string")
        return value.strip()

    def list_field(name: str) -> list[str]:
        value = raw.get(name)
        if value is None:
            return []
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise LearnError(f"{label} field '{name}' must be a list of strings")
        return [item.strip() for item in value if item.strip()]

    problem = text_field("problem")
    use_when = list_field("use_when")
    avoid_when = list_field("avoid_when")
    steps = list_field("steps")
    expected_result = text_field("expected_result")
    attachments = list_field("attachments")
    failure_counterexample = text_field("failure_counterexample")
    success_condition = text_field("success_condition")
    evidence_conflict = list_field("evidence_conflict")
    temporary_authorization = text_field("temporary_authorization")

    one_time = raw.get("one_time", False)
    if not isinstance(one_time, bool):
        raise LearnError(f"{label} field 'one_time' must be a boolean")
    occurrences = raw.get("occurrences", 1)
    if type(occurrences) is not int or occurrences < 1:
        raise LearnError(f"{label} field 'occurrences' must be a positive integer")
    scope = raw.get("scope")
    if scope is not None and scope not in {"general", "project_specific", "mixed"}:
        raise LearnError(f"{label} field 'scope' must be general, project_specific or mixed")

    project = raw.get("project")
    if project is not None:
        if not isinstance(project, str) or not PROJECT_RE.fullmatch(project):
            raise LearnError(f"{label} field 'project' must be a lowercase project alias")
    if source_project and project and project != source_project:
        raise LearnError(f"{label} project conflicts with source project")
    resolved_project = project or source_project
    verification = normalize_verification(raw.get("verification"), f"{label} verification")

    project_specific = raw.get("project_specific")
    if project_specific is not None:
        if isinstance(project_specific, str):
            project_specific = project_specific.strip() or None
        elif isinstance(project_specific, dict):
            if not project_specific:
                project_specific = None
            else:
                project_specific = copy.deepcopy(project_specific)
                for key in ("problem", "expected_result", "failure_counterexample", "success_condition"):
                    if key in project_specific and not isinstance(project_specific[key], str):
                        raise LearnError(f"{label} project_specific.{key} must be a string")
                for key in ("use_when", "avoid_when", "steps", "attachments"):
                    if key in project_specific:
                        value = project_specific[key]
                        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                            raise LearnError(f"{label} project_specific.{key} must be a list of strings")
                if "verification" in project_specific:
                    project_specific["verification"] = normalize_verification(
                        project_specific["verification"], f"{label} project_specific verification"
                    )
        else:
            raise LearnError(f"{label} field 'project_specific' must be an object or string")

    if scope == "mixed" and not project_specific:
        raise LearnError(f"{label} scope 'mixed' requires project_specific content")
    has_content = any(
        [
            problem,
            use_when,
            avoid_when,
            steps,
            expected_result,
            verification,
            project_specific,
            one_time,
            temporary_authorization,
        ]
    )
    if not has_content:
        raise LearnError(f"{label} has no experience content")
    return {
        "problem": problem,
        "use_when": use_when,
        "avoid_when": avoid_when,
        "steps": steps,
        "expected_result": expected_result,
        "verification": verification,
        "attachments": attachments,
        "failure_counterexample": failure_counterexample,
        "success_condition": success_condition,
        "evidence_conflict": evidence_conflict,
        "temporary_authorization": temporary_authorization,
        "one_time": one_time,
        "occurrences": occurrences,
        "scope": scope,
        "project": resolved_project,
        "project_specific": project_specific,
    }


def unique_key_name(clean_key: str, existing: dict, reserved=()) -> str:
    if clean_key not in existing and clean_key not in reserved:
        return clean_key
    suffix = 2
    while f"{clean_key}_{suffix}" in existing or f"{clean_key}_{suffix}" in reserved:
        suffix += 1
    return f"{clean_key}_{suffix}"


def sanitize_value(value, markers: list[str]):
    if isinstance(value, str):
        count = 0
        result = value
        for marker in markers:
            if marker and marker in result:
                count += result.count(marker)
                result = result.replace(marker, "[REDACTED]")
        return result, count
    if isinstance(value, list):
        result = []
        total = 0
        for item in value:
            clean, count = sanitize_value(item, markers)
            result.append(clean)
            total += count
        return result, total
    if isinstance(value, dict):
        result = {}
        total = 0
        for key, item in value.items():
            clean_key, key_count = sanitize_value(key, markers)
            clean_value, value_count = sanitize_value(item, markers)
            clean_key = unique_key_name(clean_key, result)
            result[clean_key] = clean_value
            total += key_count + value_count
        return result, total
    return value, 0


def is_meaningful_context_value(value) -> bool:
    if not isinstance(value, str):
        return False
    stripped = value.strip()
    if len(stripped) < MIN_CONTEXT_VALUE_LENGTH:
        return False
    if stripped == "[REDACTED]":
        return False
    return stripped.lower() not in GENERIC_CONTEXT_VALUES


def _is_context_word_char(char: str) -> bool:
    return bool(char) and char.isascii() and (char.isalnum() or char == "_")


def context_boundaries_ok(text: str, index: int, needle: str) -> bool:
    if _is_context_word_char(needle[0]) and index > 0:
        if _is_context_word_char(text[index - 1]):
            return False
    end = index + len(needle)
    if _is_context_word_char(needle[-1]) and end < len(text):
        if _is_context_word_char(text[end]):
            return False
    return True


def normalize_context_text(text: str) -> str:
    return "".join(char for char in text if not char.isspace()).casefold()


def normalized_context_with_map(text: str):
    chars = []
    origins = []
    for index, char in enumerate(text):
        if char.isspace():
            continue
        for folded in char.casefold():
            chars.append(folded)
            origins.append(index)
    return "".join(chars), origins


def context_uses_substring(value: str) -> bool:
    stripped = value.strip()
    if not is_meaningful_context_value(stripped):
        return False
    return len(stripped) >= 8 or any(char in "-_=/:.@" for char in stripped)


def normalized_context_spans(text: str, value: str, substring: bool):
    needle = normalize_context_text(value.strip())
    if not needle or not isinstance(text, str):
        return []
    normalized, origins = normalized_context_with_map(text)
    spans = []
    start = 0
    while start <= len(normalized) - len(needle):
        index = normalized.find(needle, start)
        if index == -1:
            break
        if substring or context_boundaries_ok(normalized, index, needle):
            orig_start = origins[index]
            orig_end = origins[index + len(needle) - 1] + 1
            spans.append((orig_start, orig_end))
            start = index + len(needle)
        else:
            start = index + 1
    return spans


def contains_context_value(text: str, value: str) -> bool:
    if not is_meaningful_context_value(value) or not isinstance(text, str):
        return False
    return bool(normalized_context_spans(text, value, context_uses_substring(value)))


def replace_bounded_value(text: str, value: str):
    if not is_meaningful_context_value(value):
        return text, 0
    spans = normalized_context_spans(text, value, context_uses_substring(value))
    if not spans:
        return text, 0
    parts = []
    last = 0
    for start, end in spans:
        parts.append(text[last:start])
        parts.append("[REDACTED]")
        last = end
    parts.append(text[last:])
    return "".join(parts), len(spans)


def replace_all(text: str, forbidden: list[str]):
    count = 0
    result = text
    for item in forbidden:
        if not is_meaningful_context_value(item):
            continue
        result, found = replace_bounded_value(result, item)
        count += found
    return result, count


def scrub_structure(value, forbidden: list[str], protected_keys=()):
    protected = set(protected_keys)
    if isinstance(value, str):
        return replace_all(value, forbidden)
    if isinstance(value, list):
        result = []
        total = 0
        for item in value:
            clean, count = scrub_structure(item, forbidden, protected)
            result.append(clean)
            total += count
        return result, total
    if isinstance(value, dict):
        result = {}
        total = 0
        for key, item in value.items():
            if key in protected:
                clean_key, key_count = key, 0
            else:
                clean_key, key_count = scrub_structure(key, forbidden, protected)
                clean_key = unique_key_name(clean_key, result, protected)
            clean_value, value_count = scrub_structure(item, forbidden, protected)
            if key in protected and clean_key in result:
                clean_key = unique_key_name(clean_key, result, protected)
            result[clean_key] = clean_value
            total += key_count + value_count
        return result, total
    return value, 0


def collect_leaf_strings(value) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        result = []
        for item in value:
            result.extend(collect_leaf_strings(item))
        return result
    if isinstance(value, dict):
        result = []
        for key in sorted(value):
            result.extend(collect_leaf_strings(value[key]))
        return result
    return []


def load_skill_version(skill_dir: Path):
    module = runpy.run_path(str(EVIDENCE_SCRIPT))
    return module["skill_version"](skill_dir)


def collect_source_records(source: dict, base_dir: Path, markers: list[str]):
    kind = source["kind"]
    source_id = source["id"]
    if kind == "existing_skill":
        skill_dir = resolve_contained(base_dir, source.get("skill_dir"), f"source '{source_id}' skill_dir")
        if not skill_dir.is_dir():
            raise LearnError(f"source '{source_id}' skill_dir is missing")
        entry_md = skill_dir / "SKILL.md"
        if entry_md.is_symlink() or not entry_md.is_file():
            raise LearnError(f"source '{source_id}' skill_dir must contain SKILL.md")
        try:
            skill_text = entry_md.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise LearnError(f"cannot read source '{source_id}' SKILL.md: {exc}") from None
        name, description, error = parse_frontmatter(skill_text)
        if error or not validate_name(name) or name != skill_dir.name or is_draft(skill_text):
            return [], "invalid_existing_skill"
        try:
            loaded_name, version = load_skill_version(skill_dir)
        except (ValueError, OSError):
            return [], "invalid_existing_skill"
        if loaded_name != name:
            return [], "invalid_existing_skill"
        raw_record = source.get("experience")
        if raw_record is None:
            raw_record = {"problem": description}
        record = normalize_record(
            raw_record, f"source '{source_id}' experience", source.get("project")
        )
        entry = {
            "record": record,
            "ref": name,
            "agent": source.get("agent"),
            "source_project": source.get("project"),
            "skill": {"skill_name": name, "skill_version": version},
            "force_one_time": False,
        }
        return [entry], None

    if kind == "one_time_instruction" and "experience" in source:
        record = normalize_record(
            source["experience"], f"source '{source_id}' experience", source.get("project")
        )
        entry = {
            "record": record,
            "ref": source_id,
            "agent": source.get("agent"),
            "source_project": source.get("project"),
            "skill": None,
            "force_one_time": True,
        }
        return [entry], None

    if "file" not in source:
        raise LearnError(f"source '{source_id}' requires a file")
    target = resolve_contained(base_dir, source["file"], f"source '{source_id}' file")
    data = load_json_file(target, f"source '{source_id}' file")
    if not isinstance(data, dict):
        raise LearnError(f"source '{source_id}' file must contain a JSON object")
    unknown = sorted(set(data) - {"excerpt_id", "report_id", "records", "record"})
    if unknown:
        raise LearnError(f"source '{source_id}' file has unknown field(s): {', '.join(unknown)}")
    raw_records = data.get("records")
    if raw_records is None:
        if "record" in data:
            raw_records = [data["record"]]
        else:
            raise LearnError(f"source '{source_id}' file requires records")
    if not isinstance(raw_records, list) or not raw_records:
        raise LearnError(f"source '{source_id}' records must be a non-empty list")
    ref = data.get("excerpt_id") or data.get("report_id") or source_id
    if not isinstance(ref, str) or not ref.strip():
        raise LearnError(f"source '{source_id}' excerpt reference must be a string")
    ref = ref.strip()
    if len(ref) > 120 or "\n" in ref or "\r" in ref:
        raise LearnError(f"source '{source_id}' excerpt reference is invalid")
    entries = []
    for index, raw_record in enumerate(raw_records):
        record = normalize_record(
            raw_record, f"source '{source_id}' record #{index + 1}", source.get("project")
        )
        entries.append(
            {
                "record": record,
                "ref": ref,
                "agent": source.get("agent"),
                "source_project": source.get("project"),
                "skill": None,
                "force_one_time": kind == "one_time_instruction",
            }
        )
    return entries, None


def new_state() -> dict:
    return {
        "schema": SCHEMA,
        "candidates": {},
        "rejected": {},
        "project_write": [],
        "marker_digests": [],
    }


def load_state(store, must_exist: bool = True) -> dict:
    store = Path(store)
    if store.exists() and not store.is_dir():
        raise LearnError("store path must be a directory")
    path = store / "state.json"
    if not path.is_file():
        if must_exist:
            raise LearnError("store is missing or uninitialized")
        return new_state()
    data = load_json_file(path, "store state")
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise LearnError("store state is invalid")
    candidates = data.get("candidates")
    rejected = data.get("rejected")
    project_write = data.get("project_write")
    marker_digests = data.get("marker_digests")
    if (
        not isinstance(candidates, dict)
        or not isinstance(rejected, dict)
        or not isinstance(project_write, list)
        or not isinstance(marker_digests, list)
    ):
        raise LearnError("store state is invalid")
    for project in project_write:
        if not isinstance(project, str) or not PROJECT_RE.fullmatch(project):
            raise LearnError("store state is invalid")
    return data


def save_state(store, state: dict) -> None:
    store = Path(store)
    if store.exists() and not store.is_dir():
        raise LearnError("store path must be a directory")
    store.mkdir(parents=True, exist_ok=True)
    write_text_file(store / "state.json", pretty_json(state))


def record_rejection(state: dict, candidate_id: str, stage: str, reasons: list[str], blocked_step: str) -> dict:
    decision = {
        "candidate_id": candidate_id,
        "stage": stage,
        "reasons": sorted(set(reasons)),
        "blocked_step": blocked_step,
    }
    if candidate_id not in state["candidates"]:
        state["rejected"][candidate_id] = decision
    return decision


def ingest_entry(state: dict, source: dict, entry: dict, markers: list[str]) -> dict:
    record, redaction_count = sanitize_value(entry["record"], markers)
    origin_project = record["project"]
    project_specific = record["project_specific"]
    scope = record["scope"]
    has_general_core = any(
        [
            record["problem"],
            record["use_when"],
            record["avoid_when"],
            record["steps"],
            record["expected_result"],
            record["verification"],
        ]
    )
    if scope == "project_specific":
        base_classification = "project_specific"
    elif project_specific:
        if scope == "mixed" or has_general_core:
            base_classification = "mixed"
        else:
            base_classification = "project_specific"
    else:
        base_classification = "general"

    norm_problem = normalize_token(record["problem"])
    norm_steps = [normalize_token(step) for step in record["steps"]]
    norm_expected = normalize_token(record["expected_result"])
    if base_classification == "project_specific":
        identity = {
            "kind": "project_specific",
            "project": origin_project,
            "problem": norm_problem,
            "steps": norm_steps,
            "expected": norm_expected,
            "project_specific": project_specific,
        }
    else:
        identity = {
            "kind": "general",
            "problem": norm_problem,
            "steps": norm_steps,
            "expected": norm_expected,
        }
    candidate_id = experience_id(identity)

    if source["kind"] == "one_time_instruction" or entry.get("force_one_time") or record["one_time"]:
        decision = record_rejection(state, candidate_id, "ingest", ["one_time_instruction"], "ingest")
        return {"action": "rejected", "rejected": decision}
    if record["temporary_authorization"]:
        decision = record_rejection(state, candidate_id, "ingest", ["temporary_authorization"], "ingest")
        return {"action": "rejected", "rejected": decision}

    parts_input = []
    project_data = None
    if base_classification == "mixed":
        parts_input = [{"project": origin_project, "data": project_specific}]
    elif base_classification == "project_specific":
        project_data = project_specific

    source_entry = {
        "source_id": source["id"],
        "kind": source["kind"],
        "ref": entry["ref"],
    }
    if origin_project:
        source_entry["project"] = origin_project
    if entry.get("agent"):
        source_entry["agent"] = entry["agent"]
    if entry.get("skill"):
        source_entry["skill_name"] = entry["skill"]["skill_name"]
        source_entry["skill_version"] = entry["skill"]["skill_version"]
    source_entry, metadata_redactions = sanitize_value(source_entry, markers)
    redaction_count += metadata_redactions
    skill_version = source_entry.get("skill_version", "")
    source_key = "|".join([source_entry["source_id"], source_entry["ref"], skill_version])

    existing = state["candidates"].get(candidate_id)
    if existing is None:
        state["rejected"].pop(candidate_id, None)
        source_projects = [origin_project] if origin_project else []
        candidate = {
            "id": candidate_id,
            "status": "ingested",
            "base_classification": base_classification,
            "origin_project": origin_project,
            "source_projects": source_projects,
            "problem": record["problem"],
            "conditions": {
                "use_when": list(record["use_when"]),
                "avoid_when": list(record["avoid_when"]),
            },
            "steps": list(record["steps"]),
            "expected_result": record["expected_result"],
            "verification": record["verification"],
            "attachments": list(record["attachments"]),
            "failure_counterexample": record["failure_counterexample"] or None,
            "success_condition": record["success_condition"] or None,
            "evidence_conflict": list(record["evidence_conflict"]),
            "project_data": project_data,
            "parts_input": parts_input,
            "occurrence_count": record["occurrences"],
            "source_counts": {source_key: record["occurrences"]},
            "sources": [source_entry],
            "redactions": redaction_count,
            "route": None,
            "admission": None,
        }
        state["candidates"][candidate_id] = candidate
        return {"action": "new", "id": candidate_id}

    if source_key not in existing["source_counts"]:
        existing["source_counts"][source_key] = record["occurrences"]
        existing["occurrence_count"] = sum(existing["source_counts"].values())
        if source_entry not in existing["sources"]:
            existing["sources"].append(source_entry)
            existing["sources"].sort(key=canonical_json)
        source_projects = set(candidate_source_projects(existing))
        if origin_project:
            source_projects.add(origin_project)
        existing["source_projects"] = sorted(source_projects)
        cross_project = bool(origin_project) and origin_project != existing.get("origin_project")
        if not cross_project:
            existing["conditions"]["use_when"] = sorted(
                set(existing["conditions"]["use_when"]) | set(record["use_when"])
            )
            existing["conditions"]["avoid_when"] = sorted(
                set(existing["conditions"]["avoid_when"]) | set(record["avoid_when"])
            )
            existing["attachments"] = sorted(set(existing["attachments"]) | set(record["attachments"]))
            existing["evidence_conflict"] = sorted(
                set(existing["evidence_conflict"]) | set(record["evidence_conflict"])
            )
            current_verification = existing["verification"]
            incoming_verification = record["verification"]
            if current_verification is None or (
                not current_verification.get("authorized")
                and incoming_verification
                and incoming_verification.get("authorized")
            ):
                existing["verification"] = incoming_verification
            if not existing["failure_counterexample"] and record["failure_counterexample"]:
                existing["failure_counterexample"] = record["failure_counterexample"]
            if not existing["success_condition"] and record["success_condition"]:
                existing["success_condition"] = record["success_condition"]
        if base_classification == "mixed" and parts_input:
            known = {canonical_json(item) for item in existing["parts_input"]}
            for item in parts_input:
                if canonical_json(item) not in known:
                    existing["parts_input"].append(item)
                    known.add(canonical_json(item))
            existing["parts_input"].sort(
                key=lambda item: ((item.get("project") or ""), canonical_json(item.get("data")))
            )
            if existing["parts_input"]:
                existing["base_classification"] = "mixed"
        existing["redactions"] = max(existing.get("redactions", 0), redaction_count)
        existing["status"] = "ingested"
        existing["route"] = None
        existing["admission"] = None
        state["rejected"].pop(candidate_id, None)
        return {"action": "merged", "id": candidate_id}
    state["rejected"].pop(candidate_id, None)
    return {"action": "merged", "id": candidate_id}


def ingest_command(store, manifest_path, authorize) -> dict:
    manifest, markers = load_manifest(manifest_path)
    base_dir = Path(manifest_path).resolve().parent
    authorize_set = set(authorize or [])
    state = load_state(store, must_exist=False)
    state["marker_digests"] = sorted(
        set(state.get("marker_digests", [])) | {sha256_text(marker) for marker in markers}
    )
    processed = 0
    skipped = 0
    new_count = 0
    merged_count = 0
    ingest_rejected = []
    actions = []

    for source in manifest["sources"]:
        source_id = source["id"]
        if source.get("authorized") is False:
            skipped += 1
            continue
        if source.get("authorized") is not True and source_id not in authorize_set:
            skipped += 1
            continue
        processed += 1
        entries, source_rejection = collect_source_records(source, base_dir, markers)
        if source_rejection:
            rejected_id = experience_id({"kind": "rejected_source", "source_id": source_id})
            decision = record_rejection(state, rejected_id, "ingest", [source_rejection], "ingest")
            ingest_rejected.append(decision)
            continue
        for entry in entries:
            outcome = ingest_entry(state, source, entry, markers)
            if outcome["action"] == "rejected":
                ingest_rejected.append(outcome["rejected"])
            else:
                if outcome["action"] == "new":
                    new_count += 1
                else:
                    merged_count += 1
                actions.append({"id": outcome["id"], "action": outcome["action"]})

    save_state(store, state)
    rejected_count = len(ingest_rejected)
    return {
        "command": "ingest",
        "schema": SCHEMA,
        "outcome": "partial" if rejected_count else "success",
        "counts": {
            "sources_processed": processed,
            "sources_skipped_unauthorized": skipped,
            "ingested_new": new_count,
            "merged_duplicates": merged_count,
            "rejected": rejected_count,
        },
        "candidates": actions,
        "rejected": ingest_rejected,
    }


def public_sources(candidate: dict) -> list[dict]:
    result = []
    for source in candidate.get("sources", []):
        item = {
            key: source[key]
            for key in ("source_id", "kind", "ref", "agent", "skill_name", "skill_version")
            if key in source and source[key] is not None
        }
        result.append(item)
    result.sort(key=canonical_json)
    return result


def candidate_source_projects(candidate: dict) -> list[str]:
    projects = set()
    for project in candidate.get("source_projects") or []:
        if isinstance(project, str) and project:
            projects.add(project)
    if candidate.get("origin_project"):
        projects.add(candidate["origin_project"])
    for source in candidate.get("sources", []):
        project = source.get("project")
        if isinstance(project, str) and project:
            projects.add(project)
    for part_input in candidate.get("parts_input") or []:
        project = part_input.get("project")
        if isinstance(project, str) and project:
            projects.add(project)
    return sorted(projects)


def shared_forbidden_values(source_projects, parts_input, markers=()):
    forbidden = {marker for marker in markers if is_meaningful_context_value(marker)}
    for project in source_projects or []:
        if is_meaningful_context_value(project):
            forbidden.add(project.strip())
    for part_input in parts_input or []:
        project = part_input.get("project")
        if is_meaningful_context_value(project):
            forbidden.add(project.strip())
        forbidden.update(
            value.strip()
            for value in collect_leaf_strings(part_input.get("data"))
            if is_meaningful_context_value(value)
        )
    return sorted(
        {item for item in forbidden if is_meaningful_context_value(item)},
        key=lambda item: (-len(item), item),
    )


def shared_export_forbidden_values(state: dict) -> list[str]:
    forbidden = set()
    for candidate in state.get("candidates", {}).values():
        forbidden.update(
            project.strip()
            for project in candidate_source_projects(candidate)
            if is_meaningful_context_value(project)
        )
        for part_input in candidate.get("parts_input") or []:
            forbidden.update(
                value.strip()
                for value in collect_leaf_strings(part_input.get("data"))
                if is_meaningful_context_value(value)
            )
        if candidate.get("project_data") is not None:
            forbidden.update(
                value.strip()
                for value in collect_leaf_strings(candidate["project_data"])
                if is_meaningful_context_value(value)
            )
    return sorted(
        {item for item in forbidden if is_meaningful_context_value(item)},
        key=lambda item: (-len(item), item),
    )


def iter_structured_string_values(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from iter_structured_string_values(item)
    elif isinstance(value, dict):
        for key in sorted(value):
            yield from iter_structured_string_values(value[key])


def structured_leak_match(value, forbidden: list[str]) -> str | None:
    for text_value in iter_structured_string_values(value):
        for item in forbidden:
            if contains_context_value(text_value, item):
                return item.strip()
    return None


def scrub_shared_candidate(candidate: dict, forbidden: list[str]) -> int:
    total = 0
    for key in TEXT_FIELDS:
        if isinstance(candidate.get(key), str):
            clean, count = replace_all(candidate[key], forbidden)
            candidate[key] = clean
            total += count
    for key in CONDITION_FIELDS:
        clean, count = scrub_structure(candidate["conditions"].get(key, []), forbidden)
        candidate["conditions"][key] = clean
        total += count
    for key in LIST_FIELDS:
        clean, count = scrub_structure(candidate.get(key, []), forbidden)
        candidate[key] = clean
        total += count
    if isinstance(candidate.get("verification"), dict):
        clean, count = scrub_structure(
            candidate["verification"], forbidden, protected_keys=VERIFICATION_FIELDS
        )
        candidate["verification"] = clean
        total += count
    candidate["redactions"] = candidate.get("redactions", 0) + total
    return total


def candidate_shared_body(candidate: dict) -> dict:
    return {
        "problem": candidate.get("problem", ""),
        "conditions": candidate.get("conditions", {}),
        "steps": candidate.get("steps", []),
        "expected_result": candidate.get("expected_result", ""),
        "verification": candidate.get("verification"),
        "attachments": candidate.get("attachments", []),
        "failure_counterexample": candidate.get("failure_counterexample"),
        "success_condition": candidate.get("success_condition"),
        "evidence_conflict": candidate.get("evidence_conflict", []),
        "sources": public_sources(candidate),
    }


def build_mixed_part(base: dict, general_id: str, part_input: dict) -> dict:
    project = part_input.get("project")
    data = part_input.get("data")
    part = {
        "id": None,
        "status": "ingested",
        "base_classification": "mixed_part",
        "derived_from": general_id,
        "origin_project": project,
        "problem": base["problem"],
        "conditions": {
            "use_when": list(base["conditions"]["use_when"]),
            "avoid_when": list(base["conditions"]["avoid_when"]),
        },
        "steps": list(base["steps"]),
        "expected_result": base["expected_result"],
        "verification": copy.deepcopy(base["verification"]),
        "attachments": list(base["attachments"]),
        "failure_counterexample": base["failure_counterexample"],
        "success_condition": base["success_condition"],
        "evidence_conflict": list(base.get("evidence_conflict", [])),
        "project_data": data,
        "parts_input": [],
        "occurrence_count": base["occurrence_count"],
        "source_counts": dict(base["source_counts"]),
        "sources": copy.deepcopy(base["sources"]),
        "redactions": base.get("redactions", 0),
        "route": None,
        "admission": None,
        "references": [general_id],
    }
    if isinstance(data, dict):
        if isinstance(data.get("problem"), str) and data["problem"].strip():
            part["problem"] = data["problem"].strip()
        for key in ("expected_result", "failure_counterexample", "success_condition"):
            if isinstance(data.get(key), str) and data[key].strip():
                part[key] = data[key].strip()
        for key in CONDITION_FIELDS:
            if isinstance(data.get(key), list):
                part["conditions"][key] = [item.strip() for item in data[key] if item.strip()]
        for key in ("steps", "attachments"):
            if isinstance(data.get(key), list):
                part[key] = [item.strip() for item in data[key] if item.strip()]
        if isinstance(data.get("verification"), dict):
            verification = data["verification"]
            part["verification"] = {
                "method": str(verification.get("method", "")).strip(),
                "sample": str(verification.get("sample", "")).strip(),
                "authorized": verification.get("authorized") is True,
            }
    elif isinstance(data, str) and data.strip():
        part["project_data"] = {"config": data.strip()}
    part_id = experience_id(
        {"kind": "mixed_part", "general_id": general_id, "project": project, "data": data}
    )
    part["id"] = part_id
    return part


def route_part_candidate(part: dict, general_id: str, granted: set[str]) -> None:
    project = part.get("origin_project")
    part["admission"] = None
    route = {
        "classification": "mixed_part",
        "part": "project",
        "destination": "handoff",
        "status": "routed",
        "reasons": [],
        "references": [general_id],
        "blocked_step": None,
    }
    if not project:
        route.update(
            {
                "status": "pending_evidence",
                "reasons": ["missing_project_assignment"],
                "blocked_step": "route",
            }
        )
        part["status"] = "pending_evidence"
    elif project in granted:
        route["destination"] = f"project:{project}"
        part["status"] = "routed"
    else:
        route.update(
            {
                "status": "pending_handoff",
                "reasons": ["missing_project_write_permission"],
                "blocked_step": "route",
            }
        )
        part["status"] = "pending_handoff"
    part["route"] = route


def route_command(store, project_write_args) -> dict:
    state = load_state(store, must_exist=True)
    granted = set(state.get("project_write", []))
    for project in project_write_args or []:
        if not isinstance(project, str) or not PROJECT_RE.fullmatch(project):
            raise LearnError(f"invalid project alias for --project-write: {project}")
        granted.add(project)
    state["project_write"] = sorted(granted)
    candidates = state["candidates"]
    existing_derived = {cid for cid, cand in candidates.items() if cand.get("derived_from")}
    owner_part_ids = {}

    for cid in sorted(list(candidates.keys())):
        candidate = candidates[cid]
        if candidate.get("derived_from"):
            continue
        base_classification = candidate.get("base_classification")
        origin_project = candidate.get("origin_project")
        parts_input = candidate.get("parts_input") or []
        candidate["admission"] = None

        if base_classification in ("general", "mixed"):
            parts_input = sorted(
                parts_input,
                key=lambda item: ((item.get("project") or ""), canonical_json(item.get("data"))),
            )
            forbidden = shared_forbidden_values(
                candidate_source_projects(candidate), parts_input
            )
            scrub_shared_candidate(candidate, forbidden)
            body = candidate_shared_body(candidate)
            leak = structured_leak_match(body, forbidden)
            if leak is not None:
                candidates.pop(cid, None)
                record_rejection(state, cid, "route", ["privacy_scan_failed"], "route")
                continue
            if base_classification == "mixed":
                part_objects = [build_mixed_part(candidate, cid, item) for item in parts_input]
                part_ids = sorted(part["id"] for part in part_objects)
                owner_part_ids[cid] = set(part_ids)
                candidate["route"] = {
                    "classification": "mixed",
                    "part": "general",
                    "destination": "shared",
                    "status": "routed",
                    "reasons": [],
                    "references": [],
                    "derived_parts": part_ids,
                    "blocked_step": None,
                }
                candidate["status"] = "routed"
                for part in part_objects:
                    route_part_candidate(part, cid, granted)
                    candidates[part["id"]] = part
            else:
                owner_part_ids[cid] = set()
                candidate["route"] = {
                    "classification": "general",
                    "destination": "shared",
                    "status": "routed",
                    "reasons": [],
                    "references": [],
                    "derived_parts": [],
                    "blocked_step": None,
                }
                candidate["status"] = "routed"
        elif base_classification == "project_specific":
            owner_part_ids[cid] = set()
            route = {
                "classification": "project_specific",
                "destination": "handoff",
                "status": "routed",
                "reasons": [],
                "references": [],
                "derived_parts": [],
                "blocked_step": None,
            }
            if not origin_project:
                route.update(
                    {
                        "status": "pending_evidence",
                        "reasons": ["missing_project_assignment"],
                        "blocked_step": "route",
                    }
                )
                candidate["status"] = "pending_evidence"
            elif origin_project in granted:
                route["destination"] = f"project:{origin_project}"
                candidate["status"] = "routed"
            else:
                route.update(
                    {
                        "status": "pending_handoff",
                        "reasons": ["missing_project_write_permission"],
                        "blocked_step": "route",
                    }
                )
                candidate["status"] = "pending_handoff"
            candidate["route"] = route
        else:
            raise LearnError("store state has invalid classification")

    for derived_id in sorted(existing_derived):
        current = candidates.get(derived_id)
        owner = current.get("derived_from") if current else None
        if owner not in owner_part_ids or derived_id not in owner_part_ids[owner]:
            candidates.pop(derived_id, None)

    save_state(store, state)
    routes = []
    for cid in sorted(candidates):
        candidate = candidates[cid]
        route = candidate.get("route") or {}
        routes.append(
            {
                "id": cid,
                "classification": route.get("classification"),
                "destination": route.get("destination"),
                "status": route.get("status", candidate.get("status")),
                "reasons": route.get("reasons", []),
                "references": route.get("references", []),
                "derived_parts": route.get("derived_parts", []),
            }
        )
    counts = summarize_status_counts(state)
    partial = bool(state["rejected"]) or any(
        candidate.get("status") != "routed" for candidate in candidates.values()
    )
    return {
        "command": "route",
        "schema": SCHEMA,
        "outcome": "partial" if partial else "success",
        "counts": counts,
        "routes": routes,
        "rejected": [state["rejected"][cid] for cid in sorted(state["rejected"])],
    }


def build_criteria(candidate: dict):
    criteria = []
    missing = []
    reasons = []

    def add(name: str, satisfied: bool, basis: str) -> None:
        criteria.append(
            {
                "criterion": name,
                "satisfied": satisfied,
                "basis": basis,
                "blocks_step": None if satisfied else "admit",
            }
        )
        if not satisfied:
            missing.append(name)
            reasons.append(f"missing:{name}")

    problem = str(candidate.get("problem", "")).strip()
    add("problem", bool(problem), f"problem: {problem}" if problem else "missing problem; blocks admit")

    conditions = candidate.get("conditions") or {}
    use_when = conditions.get("use_when", [])
    avoid_when = conditions.get("avoid_when", [])
    if use_when and avoid_when:
        add("conditions", True, f"use_when={len(use_when)}; avoid_when={len(avoid_when)}")
    else:
        missing_parts = []
        if not use_when:
            missing_parts.append("use_when")
        if not avoid_when:
            missing_parts.append("avoid_when")
        add("conditions", False, f"missing {', '.join(missing_parts)}; blocks admit")

    steps = candidate.get("steps") or []
    add(
        "steps",
        bool(steps),
        f"{len(steps)} reusable step(s)" if steps else "missing reusable steps; blocks admit",
    )

    expected = str(candidate.get("expected_result", "")).strip()
    add(
        "expected_result",
        bool(expected),
        f"expected_result: {expected}" if expected else "missing expected_result; blocks admit",
    )

    verification = candidate.get("verification")
    details = []
    if not isinstance(verification, dict):
        details = ["method", "sample", "authorized"]
    else:
        if not str(verification.get("method", "")).strip():
            details.append("method")
        if not str(verification.get("sample", "")).strip():
            details.append("sample")
        if verification.get("authorized") is not True:
            details.append("authorized")
    if not details:
        add(
            "verification",
            True,
            f"method={verification['method']}; sample={verification['sample']}; authorized",
        )
    else:
        add(
            "verification",
            False,
            f"missing verification.{', verification.'.join(details)}; blocks admit",
        )
        if "authorized" in details and "method" not in details and "sample" not in details:
            reasons.append("verification_not_authorized")
    return criteria, missing, reasons


def summarize_status_counts(state: dict) -> dict:
    candidates = state.get("candidates", {})
    counts = {
        "candidates": len(candidates),
        "admitted": 0,
        "pending_evidence": 0,
        "pending_handoff": 0,
        "routed": 0,
        "ingested": 0,
        "rejected": len(state.get("rejected", {})),
    }
    for candidate in candidates.values():
        status = candidate.get("status", "unknown")
        counts[status] = counts.get(status, 0) + 1
    return counts


def admit_command(store) -> dict:
    state = load_state(store, must_exist=True)
    candidates = state["candidates"]
    for cid in sorted(candidates):
        if candidates[cid].get("route") is None:
            raise LearnError("run route before admit")

    for cid in sorted(candidates):
        candidate = candidates[cid]
        route = candidate["route"]
        candidate["admission"] = None
        if route.get("status") == "pending_handoff":
            candidate["status"] = "pending_handoff"
            candidate["admission"] = {
                "status": "pending_handoff",
                "criteria": [],
                "missing": [],
                "reasons": list(route.get("reasons", [])),
                "blocked_step": "route",
                "conflicts": [],
            }
            continue
        if route.get("status") == "pending_evidence":
            candidate["status"] = "pending_evidence"
            candidate["admission"] = {
                "status": "pending_evidence",
                "criteria": [],
                "missing": [],
                "reasons": list(route.get("reasons", [])),
                "blocked_step": route.get("blocked_step", "route"),
                "conflicts": [],
            }
            continue

        criteria, missing, reasons = build_criteria(candidate)
        conflicts = list(candidate.get("evidence_conflict", []))
        if conflicts:
            reasons = sorted(set(reasons) | {"contradictory_evidence"})
        if candidate.get("failure_counterexample") and not candidate.get("success_condition"):
            reasons = sorted(set(reasons) | {"missing_success_condition"})
        admitted = not missing and not reasons
        if admitted:
            candidate["status"] = "admitted"
            candidate["admission"] = {
                "status": "admitted",
                "criteria": criteria,
                "missing": [],
                "reasons": [],
                "blocked_step": None,
                "conflicts": [],
            }
        else:
            candidate["status"] = "pending_evidence"
            candidate["admission"] = {
                "status": "pending_evidence",
                "criteria": criteria,
                "missing": missing,
                "reasons": sorted(set(reasons)),
                "blocked_step": "admit",
                "conflicts": conflicts,
            }

    save_state(store, state)
    results = []
    for cid in sorted(candidates):
        candidate = candidates[cid]
        admission = candidate.get("admission") or {}
        results.append(
            {
                "id": cid,
                "status": candidate.get("status"),
                "destination": (candidate.get("route") or {}).get("destination"),
                "criteria": admission.get("criteria", []),
                "missing": admission.get("missing", []),
                "reasons": admission.get("reasons", []),
                "blocked_step": admission.get("blocked_step"),
            }
        )
    counts = summarize_status_counts(state)
    partial = bool(state["rejected"]) or any(
        candidate.get("status") != "admitted" for candidate in candidates.values()
    )
    return {
        "command": "admit",
        "schema": SCHEMA,
        "outcome": "partial" if partial else "success",
        "counts": counts,
        "results": results,
    }


def build_export_payload(candidate: dict, project=None, pending: bool = False) -> dict:
    route = candidate.get("route") or {}
    admission = candidate.get("admission") or {}
    payload = {
        "schema": SCHEMA,
        "id": candidate["id"],
        "kind": "skill-candidate",
        "status": candidate.get("status"),
        "classification": route.get("classification", candidate.get("base_classification")),
        "problem": candidate.get("problem", ""),
        "conditions": {
            "use_when": list((candidate.get("conditions") or {}).get("use_when", [])),
            "avoid_when": list((candidate.get("conditions") or {}).get("avoid_when", [])),
        },
        "steps": list(candidate.get("steps", [])),
        "expected_result": candidate.get("expected_result", ""),
        "verification": candidate.get("verification"),
        "attachments": list(candidate.get("attachments", [])),
        "failure_counterexample": candidate.get("failure_counterexample"),
        "success_condition": candidate.get("success_condition"),
        "references": list(candidate.get("references", [])),
        "sources": public_sources(candidate),
        "admission": {
            "status": admission.get("status"),
            "criteria": admission.get("criteria", []),
            "missing": admission.get("missing", []),
            "reasons": admission.get("reasons", []),
            "blocked_step": admission.get("blocked_step"),
        },
    }
    destination = route.get("destination")
    if destination == "shared":
        payload["destination"] = "shared"
        payload["referenced_by"] = list(route.get("derived_parts", []))
        return payload
    if isinstance(destination, str) and destination.startswith("project:"):
        target_project = destination.split(":", 1)[1]
        payload["destination"] = destination
        payload["project"] = target_project
        if candidate.get("project_data") is not None:
            payload["project_data"] = candidate["project_data"]
        payload["referenced_by"] = []
        return payload
    payload["destination"] = destination
    if project:
        payload["project"] = project
        if candidate.get("project_data") is not None:
            payload["project_data"] = candidate["project_data"]
    if candidate.get("status") == "pending_handoff":
        payload["handoff"] = {
            "target_project": project,
            "reason": (route.get("reasons") or ["missing_project_write_permission"])[0],
            "next_step": "grant project write permission, then rerun route and admit",
        }
    elif pending:
        payload["pending"] = {
            "status": candidate.get("status"),
            "missing": admission.get("missing", []),
            "reasons": admission.get("reasons", route.get("reasons", [])),
            "blocked_step": admission.get("blocked_step", route.get("blocked_step")),
        }
    return payload


def build_trace(state: dict) -> list[dict]:
    events = []
    for cid in sorted(state["candidates"]):
        candidate = state["candidates"][cid]
        route = candidate.get("route")
        if route:
            events.append(
                {
                    "event": "routed",
                    "candidate_id": cid,
                    "classification": route.get("classification"),
                    "destination": route.get("destination"),
                    "status": route.get("status"),
                    "reasons": route.get("reasons", []),
                }
            )
        admission = candidate.get("admission")
        if admission:
            events.append(
                {
                    "event": "admission_evaluated",
                    "candidate_id": cid,
                    "status": admission.get("status"),
                    "missing": admission.get("missing", []),
                    "reasons": admission.get("reasons", []),
                    "blocked_step": admission.get("blocked_step"),
                }
            )
    for cid in sorted(state["rejected"]):
        decision = state["rejected"][cid]
        events.append(
            {
                "event": "rejected",
                "candidate_id": cid,
                "stage": decision.get("stage"),
                "reasons": decision.get("reasons", []),
                "blocked_step": decision.get("blocked_step"),
            }
        )
    events.sort(key=lambda item: (item["candidate_id"], item["event"], item.get("stage", "")))
    return events


def build_public_log(state: dict) -> dict:
    entries = []
    for cid in sorted(state["candidates"]):
        candidate = state["candidates"][cid]
        admission = candidate.get("admission") or {}
        route = candidate.get("route") or {}
        entries.append(
            {
                "candidate_id": cid,
                "outcome": candidate.get("status"),
                "destination": route.get("destination"),
                "reasons": admission.get("reasons", route.get("reasons", [])),
                "blocked_step": admission.get("blocked_step", route.get("blocked_step")),
            }
        )
    for cid in sorted(state["rejected"]):
        decision = state["rejected"][cid]
        entries.append(
            {
                "candidate_id": cid,
                "outcome": "rejected",
                "stage": decision.get("stage"),
                "reasons": decision.get("reasons", []),
                "blocked_step": decision.get("blocked_step"),
            }
        )
    entries.sort(key=lambda item: (item["candidate_id"], item.get("outcome", "")))
    return {"schema": SCHEMA, "entries": entries}


def scan_texts(texts: dict[str, str], markers: list[str]) -> list[dict]:
    matches = []
    for rel in sorted(texts):
        text = texts[rel]
        for marker in markers:
            if marker and marker in text:
                matches.append({"path": rel, "marker_sha256": sha256_text(marker)[:12]})
    return matches


def export_command(store, out_dir, markers_file):
    state = load_state(store, must_exist=True)
    markers = load_markers(markers_file)
    out = Path(out_dir)
    if out.exists():
        if not out.is_dir():
            raise LearnError("output path must be a directory")
        if any(out.iterdir()):
            raise LearnError("output directory must be empty")

    recorded_digests = set(state.get("marker_digests", []))
    provided_digests = {sha256_text(marker) for marker in markers}
    missing_digests = sorted(recorded_digests - provided_digests)
    if missing_digests:
        return {
            "command": "export",
            "schema": SCHEMA,
            "outcome": "failed",
            "marker_scan": {
                "clean": False,
                "scanned_files": 0,
                "markers_checked": len(markers),
                "recorded_marker_digests": len(recorded_digests),
                "missing_marker_digests": len(missing_digests),
                "matches": [],
            },
        }, 1

    artifacts = {}
    candidates = state["candidates"]
    for cid in sorted(candidates):
        candidate = candidates[cid]
        status = candidate.get("status")
        if status == "admitted":
            route = candidate.get("route") or {}
            destination = route.get("destination")
            if destination == "shared":
                payload = build_export_payload(candidate)
                rel = f"shared/{cid}.json"
                kind = "shared"
            elif isinstance(destination, str) and destination.startswith("project:"):
                payload = build_export_payload(candidate)
                rel = f"projects/{destination.split(':', 1)[1]}/{cid}.json"
                kind = "project"
            else:
                raise LearnError("store state has invalid destination")
        elif status == "pending_handoff":
            payload = build_export_payload(candidate, project=candidate.get("origin_project"))
            rel = f"handoff/{cid}.json"
            kind = "handoff"
        else:
            project = candidate.get("origin_project") if status == "pending_evidence" else None
            payload = build_export_payload(candidate, project=project, pending=True)
            rel = f"pending/{cid}.json"
            kind = "pending"
        artifacts[rel] = {"kind": kind, "content": pretty_json(payload)}

    artifacts["trace.json"] = {
        "kind": "trace",
        "content": pretty_json({"schema": SCHEMA, "events": build_trace(state)}),
    }
    artifacts["public_log.json"] = {
        "kind": "public_log",
        "content": pretty_json(build_public_log(state)),
    }
    counts = summarize_status_counts(state)

    def manifest_text(clean_value: bool) -> str:
        entries = [
            {
                "path": rel,
                "kind": artifacts[rel]["kind"],
                "sha256": sha256_text(artifacts[rel]["content"]),
            }
            for rel in sorted(artifacts)
        ]
        payload = {
            "schema": SCHEMA,
            "counts": counts,
            "artifacts": entries,
            "marker_scan": {
                "clean": clean_value,
                "scanned_files": len(artifacts) + 1,
                "markers_checked": len(markers),
                "recorded_marker_digests": len(state.get("marker_digests", [])),
            },
        }
        return pretty_json(payload)

    texts = {rel: artifacts[rel]["content"] for rel in artifacts}
    texts["manifest.json"] = manifest_text(True)
    matches = scan_texts(texts, markers)
    shared_forbidden = shared_export_forbidden_values(state)
    seen_matches = {(match["path"], match["marker_sha256"]) for match in matches}
    for rel, text in sorted(texts.items()):
        if rel.startswith("shared/"):
            payload = json.loads(text)
            leaked = structured_leak_match(payload, shared_forbidden)
            if leaked is not None:
                key = (rel, sha256_text(leaked)[:12])
                if key not in seen_matches:
                    seen_matches.add(key)
                    matches.append({"path": rel, "marker_sha256": key[1]})
    if matches:
        return {
            "command": "export",
            "schema": SCHEMA,
            "outcome": "failed",
            "marker_scan": {
                "clean": False,
                "scanned_files": len(texts),
                "markers_checked": len(markers),
                "matches": matches,
            },
        }, 1

    out.mkdir(parents=True, exist_ok=True)
    for rel in sorted(texts):
        write_text_file(out / rel, texts[rel])
    partial = bool(state["rejected"]) or any(
        candidate.get("status") != "admitted" for candidate in candidates.values()
    )
    result = {
        "command": "export",
        "schema": SCHEMA,
        "outcome": "partial" if partial else "success",
        "counts": counts,
        "files": [{"path": rel, "sha256": sha256_text(texts[rel])} for rel in sorted(texts)],
        "marker_scan": {
            "clean": True,
            "scanned_files": len(texts),
            "markers_checked": len(markers),
        },
    }
    return result, 1 if partial else 0


def scan_command(directory, markers_file):
    root = Path(directory)
    if not root.is_dir():
        raise LearnError("scan directory is missing")
    markers = load_markers(markers_file)
    texts = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            rel = path.relative_to(root).as_posix()
            try:
                texts[rel] = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                texts[rel] = path.read_bytes().decode("utf-8", errors="replace")
    matches = scan_texts(texts, markers)
    clean = not matches
    return {
        "command": "scan",
        "schema": SCHEMA,
        "clean": clean,
        "scanned_files": len(texts),
        "markers_checked": len(markers),
        "matches": matches,
    }, 0 if clean else 1


def next_step_text(candidate: dict) -> str:
    status = candidate.get("status")
    route = candidate.get("route") or {}
    admission = candidate.get("admission") or {}
    if status == "admitted":
        return f"none; admitted to {route.get('destination')}"
    if status == "pending_handoff":
        return (
            f"grant project write permission for {candidate.get('origin_project')} "
            "and rerun route then admit"
        )
    if status == "pending_evidence":
        step = admission.get("blocked_step") or route.get("blocked_step") or "route"
        if step == "route":
            return "assign the project or grant write permission and rerun route"
        missing = admission.get("missing") or []
        reasons = admission.get("reasons") or []
        detail = ", ".join(missing) if missing else ", ".join(reasons)
        return f"supply evidence for {detail} and rerun admit"
    if status == "routed":
        return "run admit"
    return "run route then admit"


def status_command(store) -> dict:
    state = load_state(store, must_exist=True)
    candidates = []
    for cid in sorted(state["candidates"]):
        candidate = state["candidates"][cid]
        route = candidate.get("route") or {}
        admission = candidate.get("admission") or {}
        candidates.append(
            {
                "id": cid,
                "status": candidate.get("status"),
                "classification": route.get("classification", candidate.get("base_classification")),
                "destination": route.get("destination"),
                "missing": admission.get("missing", []),
                "reasons": admission.get("reasons", route.get("reasons", [])),
                "blocked_step": admission.get("blocked_step", route.get("blocked_step")),
                "references": candidate.get("references", []),
                "referenced_by": route.get("derived_parts", []),
                "occurrence_count": candidate.get("occurrence_count", 0),
                "sources": public_sources(candidate),
                "next_step": next_step_text(candidate),
            }
        )
    rejected = [state["rejected"][cid] for cid in sorted(state["rejected"])]
    return {
        "command": "status",
        "schema": SCHEMA,
        "counts": summarize_status_counts(state),
        "candidates": candidates,
        "rejected": rejected,
    }


def print_human(result: dict) -> None:
    command = result.get("command")
    if command == "ingest":
        counts = result["counts"]
        print(
            "ingest: outcome={outcome} new={ingested_new} merged={merged_duplicates} "
            "rejected={rejected} skipped_unauthorized={sources_skipped_unauthorized}".format(
                outcome=result["outcome"], **counts
            )
        )
    elif command == "route":
        counts = result["counts"]
        print(
            "route: outcome={outcome} routed={routed} pending_handoff={pending_handoff} "
            "pending_evidence={pending_evidence} rejected={rejected}".format(
                outcome=result["outcome"], **counts
            )
        )
        for entry in result["routes"]:
            print(f"- {entry['id']}: {entry['status']} -> {entry['destination']}")
    elif command == "admit":
        counts = result["counts"]
        print(
            "admit: outcome={outcome} admitted={admitted} pending_evidence={pending_evidence} "
            "pending_handoff={pending_handoff} rejected={rejected}".format(
                outcome=result["outcome"], **counts
            )
        )
        for entry in result["results"]:
            print(f"- {entry['id']}: {entry['status']} -> {entry['destination']}")
    elif command == "status":
        counts = result["counts"]
        print(
            "candidates: {candidates} admitted={admitted} pending_evidence={pending_evidence} "
            "pending_handoff={pending_handoff} rejected={rejected}".format(**counts)
        )
        for entry in result["candidates"]:
            print(f"- {entry['id']}: {entry['status']} -> {entry['destination']} next: {entry['next_step']}")
    elif command == "export":
        scan = result["marker_scan"]
        print(
            f"export: outcome={result['outcome']} clean={scan['clean']} "
            f"scanned_files={scan['scanned_files']} markers_checked={scan['markers_checked']}"
        )
        if "files" in result:
            print(f"- wrote {len(result['files'])} file(s)")
    elif command == "scan":
        print(
            f"scan: clean={result['clean']} scanned_files={result['scanned_files']} "
            f"markers_checked={result['markers_checked']} matches={len(result['matches'])}"
        )


JSON_HINT = False


class CliParser(argparse.ArgumentParser):
    def error(self, message):
        if JSON_HINT:
            print(
                pretty_json(
                    {"schema": SCHEMA, "ok": False, "error": {"code": 2, "message": message}}
                ),
                end="",
            )
        print(f"error: {message}", file=sys.stderr)
        raise SystemExit(2)


def build_parser() -> argparse.ArgumentParser:
    parser = CliParser(
        prog="skills_learn.py",
        description="Offline experience admission and project routing kernel.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True, parser_class=CliParser)

    ingest = subparsers.add_parser("ingest", help="Ingest authorized manifests into a store")
    ingest.add_argument("--input", required=True)
    ingest.add_argument("--store", required=True)
    ingest.add_argument("--authorize", action="append", default=[])
    ingest.add_argument("--json", action="store_true")

    route = subparsers.add_parser("route", help="Route candidates to shared or project destinations")
    route.add_argument("--store", required=True)
    route.add_argument("--project-write", action="append", default=[])
    route.add_argument("--json", action="store_true")

    admit = subparsers.add_parser("admit", help="Evaluate the five admission criteria")
    admit.add_argument("--store", required=True)
    admit.add_argument("--json", action="store_true")

    status = subparsers.add_parser("status", help="Show candidate and rejection status")
    status.add_argument("--store", required=True)
    status.add_argument("--json", action="store_true")

    export = subparsers.add_parser("export", help="Export shared, project, handoff and trace views")
    export.add_argument("--store", required=True)
    export.add_argument("--out", required=True)
    export.add_argument("--markers-file", required=True)
    export.add_argument("--json", action="store_true")

    scan = subparsers.add_parser("scan", help="Scan a directory for sensitive markers")
    scan.add_argument("--dir", required=True)
    scan.add_argument("--markers-file", required=True)
    scan.add_argument("--json", action="store_true")
    return parser


def main(argv=None) -> int:
    global JSON_HINT
    configure_standard_streams()
    raw_argv = sys.argv[1:] if argv is None else list(argv)
    JSON_HINT = "--json" in raw_argv
    parser = build_parser()
    args = parser.parse_args(raw_argv)
    try:
        if args.command == "ingest":
            result = ingest_command(args.store, args.input, args.authorize)
            code = 1 if result["outcome"] == "partial" else 0
        elif args.command == "route":
            result = route_command(args.store, args.project_write)
            code = 1 if result["outcome"] == "partial" else 0
        elif args.command == "admit":
            result = admit_command(args.store)
            code = 1 if result["outcome"] == "partial" else 0
        elif args.command == "status":
            result = status_command(args.store)
            code = 0
        elif args.command == "export":
            result, code = export_command(args.store, args.out, args.markers_file)
        elif args.command == "scan":
            result, code = scan_command(args.dir, args.markers_file)
        else:
            raise LearnError("unknown command")
    except LearnError as exc:
        message = str(exc)
        if getattr(args, "json", False):
            print(
                pretty_json(
                    {"schema": SCHEMA, "ok": False, "error": {"code": 2, "message": message}}
                ),
                end="",
            )
        print(f"error: {message}", file=sys.stderr)
        return 2
    if getattr(args, "json", False):
        print(pretty_json(result), end="")
    else:
        print_human(result)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
