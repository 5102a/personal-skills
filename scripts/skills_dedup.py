#!/usr/bin/env python3
"""Offline dedup, merge and update kernel for ADMIT-02 (prefer updating existing skills).

The kernel operates only on explicit manifest, store and report paths. It never
scans real user directories, never opens network connections and never installs
skills. See docs/skills-dedup.md for the documented contract.
"""

from __future__ import annotations

import argparse
from collections import Counter
import copy
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

sys.dont_write_bytecode = True

SCHEMA = 1
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_NAME_LENGTH = 48
MAX_FILE_BYTES = 1024 * 1024
SCOPE_FIELDS = ("conditions", "projects", "roles")
MANIFEST_FIELDS = {"schema", "sensitive_markers", "candidates"}
CANDIDATE_FIELDS = {
    "id", "name", "scope", "triggers", "behavior", "steps", "dependencies", "examples", "source",
}
REQUIRED_CANDIDATE_FIELDS = {"id", "name", "scope", "triggers", "behavior", "steps"}
EXAMPLE_FIELDS = {"id", "ref"}
SOURCE_FIELDS = {"agent", "project", "kind"}
ENTRY_FIELDS = {
    "schema", "id", "name", "scope", "triggers", "behavior", "steps", "dependencies",
    "examples", "aliases", "sources", "revisions",
}
LEDGER_FIELDS = {"schema", "batches"}
BATCH_FIELDS = {"batch_sha256", "marker_digests", "report"}
LEDGER_REPORT_COUNT_KEYS = (
    "candidates", "created", "merged", "updated", "kept_separate",
    "conflicts", "rejected", "duplicate_candidates",
)
REDACTED = "[REDACTED]"
ESTIMATE_BASIS = "synthetic offline estimate only; not measured field savings"
ESTIMATE_UNIT_MINUTES = 15
TRAILING_PUNCTUATION = "。．.!！;；,，"
LIST_MARKER_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)、])\s*")


class DedupError(Exception):
    """Input or state validation failure (exit code 2)."""


def require(condition, message):
    if not condition:
        raise DedupError(message)


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def pretty_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def configure_standard_streams():
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="strict")
            except (AttributeError, OSError, ValueError):
                pass


def write_bytes(stream, data):
    buffer = getattr(stream, "buffer", None)
    if buffer is not None:
        buffer.write(data)
        buffer.flush()
        return
    stream.write(data.decode("utf-8", errors="replace"))
    stream.flush()


def encode_output(text):
    try:
        return text.encode("utf-8")
    except UnicodeError:
        raise DedupError("output could not be encoded as UTF-8") from None


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_text_file(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def write_if_changed(path, text):
    path = Path(path)
    data = text.encode("utf-8")
    if path.is_file() and path.read_bytes() == data:
        return False
    write_text_file(path, text)
    return True


def unique_json_keys(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise DedupError("duplicate JSON key in input")
        data[key] = value
    return data


def load_json_file(path, label):
    path = Path(path)
    if not path.is_file():
        raise DedupError(f"{label} is missing")
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise DedupError(f"{label} exceeds 1 MiB")
        text = path.read_text(encoding="utf-8")
    except DedupError:
        raise
    except (OSError, UnicodeError) as exc:
        raise DedupError(f"cannot read {label}: {exc}") from None
    try:
        return json.loads(text, object_pairs_hook=unique_json_keys)
    except DedupError:
        raise
    except json.JSONDecodeError as exc:
        raise DedupError(f"{label} is not valid JSON: {exc.msg}") from None


def validate_text(value, label):
    require(isinstance(value, str) and value.strip() != "", f"{label} must be a non-empty string")
    return value.strip()


def validate_text_list(value, label, *, allow_empty):
    require(isinstance(value, list), f"{label} must be a JSON array")
    require(allow_empty or len(value) > 0, f"{label} must not be empty")
    return [validate_text(item, f"{label}[{index}]") for index, item in enumerate(value)]


def validate_scope(value, label):
    require(isinstance(value, dict), f"{label} must be a JSON object")
    unknown = sorted(set(value) - set(SCOPE_FIELDS))
    require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    scope = {}
    for dimension in SCOPE_FIELDS:
        scope[dimension] = validate_text_list(
            value.get(dimension, []), f"{label}.{dimension}", allow_empty=True
        )
    return scope


def validate_examples(value, label):
    require(isinstance(value, list), f"{label} must be a JSON array")
    seen = set()
    examples = []
    for index, item in enumerate(value):
        require(
            isinstance(item, dict) and set(item) == EXAMPLE_FIELDS,
            f"{label}[{index}] must have exactly id and ref",
        )
        example_id = validate_text(item["id"], f"{label}[{index}].id")
        ref = validate_text(item["ref"], f"{label}[{index}].ref")
        require(example_id not in seen, f"{label}[{index}].id duplicates an earlier example")
        seen.add(example_id)
        examples.append({"id": example_id, "ref": ref})
    return examples


def validate_source(value, label):
    if value is None:
        return None
    require(isinstance(value, dict), f"{label} must be a JSON object")
    unknown = sorted(set(value) - SOURCE_FIELDS)
    require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    return {key: validate_text(value[key], f"{label}.{key}") for key in sorted(value)}


def validate_markers(value):
    require(isinstance(value, list), "sensitive_markers must be a JSON array")
    markers = []
    for index, item in enumerate(value):
        marker = validate_text(item, f"sensitive_markers[{index}]")
        require(marker not in markers, f"sensitive_markers[{index}] duplicates an earlier marker")
        markers.append(marker)
    return markers


def validate_candidate(raw, index):
    label = f"candidates[{index}]"
    require(isinstance(raw, dict), f"{label} must be a JSON object")
    unknown = sorted(set(raw) - CANDIDATE_FIELDS)
    require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = sorted(REQUIRED_CANDIDATE_FIELDS - set(raw))
    require(not missing, f"{label} is missing field(s): {', '.join(missing)}")
    candidate_id = validate_text(raw["id"], f"{label}.id")
    require(ID_RE.fullmatch(candidate_id) is not None, f"{label}.id must be lowercase kebab-case")
    name = validate_text(raw["name"], f"{label}.name")
    require(
        NAME_RE.fullmatch(name) is not None and len(name) <= MAX_NAME_LENGTH,
        f"{label}.name must be kebab-case up to {MAX_NAME_LENGTH} characters",
    )
    return {
        "id": candidate_id,
        "name": name,
        "scope": validate_scope(raw["scope"], f"{label}.scope"),
        "triggers": validate_text_list(raw["triggers"], f"{label}.triggers", allow_empty=False),
        "behavior": validate_text_list(raw["behavior"], f"{label}.behavior", allow_empty=False),
        "steps": validate_text_list(raw["steps"], f"{label}.steps", allow_empty=False),
        "dependencies": validate_text_list(
            raw.get("dependencies", []), f"{label}.dependencies", allow_empty=True
        ),
        "examples": validate_examples(raw.get("examples", []), f"{label}.examples"),
        "source": validate_source(raw.get("source"), f"{label}.source"),
    }


def load_manifest(path):
    data = load_json_file(path, "manifest")
    require(isinstance(data, dict), "manifest must be a JSON object")
    unknown = sorted(set(data) - MANIFEST_FIELDS)
    require(not unknown, f"manifest has unknown field(s): {', '.join(unknown)}")
    require(
        "schema" in data and type(data["schema"]) is int and data["schema"] == SCHEMA,
        f"manifest schema must be integer {SCHEMA}",
    )
    require("candidates" in data, "manifest is missing field(s): candidates")
    markers = validate_markers(data.get("sensitive_markers", []))
    raw_candidates = data["candidates"]
    require(
        isinstance(raw_candidates, list) and len(raw_candidates) > 0,
        "manifest candidates must be a non-empty JSON array",
    )
    candidates = [validate_candidate(item, index) for index, item in enumerate(raw_candidates)]
    seen = set()
    for candidate in candidates:
        require(candidate["id"] not in seen, "manifest has a duplicate candidate id")
        seen.add(candidate["id"])
    return markers, candidates


def validate_entry(raw, label):
    require(isinstance(raw, dict), f"invalid store entry: {label}")
    require(set(raw) == ENTRY_FIELDS, f"invalid store entry fields: {label}")
    require(
        type(raw["schema"]) is int and raw["schema"] == SCHEMA,
        f"invalid store entry schema: {label}",
    )
    require(isinstance(raw["id"], str) and raw["id"] != "", f"invalid store entry id: {label}")
    require(isinstance(raw["name"], str) and raw["name"] != "", f"invalid store entry name: {label}")
    validate_scope(raw["scope"], f"store entry {label} scope")
    for field in ("triggers", "behavior", "steps", "dependencies", "aliases"):
        require(
            isinstance(raw[field], list)
            and all(isinstance(item, str) and item != "" for item in raw[field]),
            f"invalid store entry {field}: {label}",
        )
    validate_examples(raw["examples"], f"store entry {label} examples")
    require(isinstance(raw["sources"], list), f"invalid store entry sources: {label}")
    for source in raw["sources"]:
        require(
            isinstance(source, dict)
            and "candidate_id" in source
            and "digest" in source
            and "name" in source
            and "source" in source,
            f"invalid store entry source: {label}",
        )
    require(isinstance(raw["revisions"], list), f"invalid store entry revisions: {label}")
    return raw


def load_ledger(path):
    data = load_json_file(path, "store ledger")
    require(isinstance(data, dict) and set(data) == LEDGER_FIELDS, "invalid store ledger fields")
    require(
        type(data["schema"]) is int and data["schema"] == SCHEMA,
        "invalid store ledger schema",
    )
    require(isinstance(data["batches"], dict), "invalid store ledger batches")
    for index, (key, batch) in enumerate(sorted(data["batches"].items())):
        require(
            isinstance(key, str) and isinstance(batch, dict) and set(batch) == BATCH_FIELDS,
            "invalid store ledger batch",
        )
        require(
            batch["batch_sha256"] == key
            and isinstance(batch["marker_digests"], list)
            and all(isinstance(item, str) for item in batch["marker_digests"])
            and isinstance(batch["report"], dict),
            "invalid store ledger batch",
        )
        validate_ledger_report(batch["report"], f"batch {index}")
    return data


def validate_ledger_report(report, label):
    require(
        isinstance(report.get("mode"), str) and report["mode"] in ("plan", "apply"),
        f"invalid store ledger report mode: {label}",
    )
    require(isinstance(report.get("ok"), bool), f"invalid store ledger report ok: {label}")
    require(
        isinstance(report.get("batch_sha256"), str) and report["batch_sha256"] != "",
        f"invalid store ledger report batch_sha256: {label}",
    )
    require(
        isinstance(report.get("state_sha256"), str) and report["state_sha256"] != "",
        f"invalid store ledger report state_sha256: {label}",
    )
    marker_digests = report.get("marker_digests")
    require(
        isinstance(marker_digests, list)
        and all(isinstance(item, str) for item in marker_digests),
        f"invalid store ledger report marker_digests: {label}",
    )
    decisions = report.get("decisions")
    require(isinstance(decisions, list), f"invalid store ledger report decisions: {label}")
    for item in decisions:
        require(
            isinstance(item, dict)
            and "candidate_id" in item
            and isinstance(item["candidate_id"], str)
            and item["candidate_id"] != ""
            and "decision" in item
            and isinstance(item["decision"], str)
            and item["decision"] != ""
            and "target" in item
            and (
                item["target"] is None
                or (isinstance(item["target"], str) and item["target"] != "")
            ),
            f"invalid store ledger report decision: {label}",
        )
    conflicts = report.get("conflicts")
    require(
        isinstance(conflicts, list),
        f"invalid store ledger report conflicts: {label}",
    )
    for item in conflicts:
        require(
            isinstance(item, dict)
            and isinstance(item.get("candidate_id"), str)
            and item["candidate_id"] != "",
            f"invalid store ledger report conflict: {label}",
        )
    reuse = report.get("reuse")
    require(isinstance(reuse, dict), f"invalid store ledger report reuse: {label}")
    for key in LEDGER_REPORT_COUNT_KEYS:
        value = reuse.get(key)
        require(
            type(value) is int and value >= 0,
            f"invalid store ledger report reuse.{key}: {label}",
        )
    duplicate_rate = reuse.get("duplicate_rate")
    require(
        type(duplicate_rate) in (int, float) and duplicate_rate >= 0,
        f"invalid store ledger report reuse.duplicate_rate: {label}",
    )
    exit_code = report.get("exit_code")
    require(
        type(exit_code) is int and exit_code in (0, 1),
        f"invalid store ledger report exit_code: {label}",
    )


def empty_ledger():
    return {"schema": SCHEMA, "batches": {}}


def load_store(store, *, allow_missing):
    store = Path(store)
    if not store.exists():
        if allow_missing:
            return {}, empty_ledger()
        raise DedupError("store is missing")
    require(store.is_dir(), "store must be a directory")
    entries = {}
    entries_dir = store / "entries"
    if entries_dir.exists():
        require(entries_dir.is_dir(), "store entries path must be a directory")
        for path in sorted(entries_dir.glob("*.json")):
            entry = validate_entry(load_json_file(path, "store entry"), path.name)
            require(entry["id"] == path.stem, "store entry id must match its file name")
            entries[entry["id"]] = entry
    ledger_path = store / "ledger.json"
    ledger = load_ledger(ledger_path) if ledger_path.exists() else empty_ledger()
    return entries, ledger


def compile_marker_pattern(markers):
    ordered = sorted(set(markers), key=lambda item: (-len(item), item))
    if not ordered:
        return None
    return re.compile("|".join(re.escape(item) for item in ordered), re.IGNORECASE)


def scan_text_for_markers(text, markers):
    pattern = compile_marker_pattern(markers)
    return pattern is not None and pattern.search(text) is not None


def extract_markers_from_data(data):
    if isinstance(data, list):
        values = data
    elif isinstance(data, dict) and isinstance(data.get("sensitive_markers"), list):
        values = data["sensitive_markers"]
    else:
        values = []
    markers = []
    for item in values:
        if isinstance(item, str) and item.strip() != "":
            marker = item.strip()
            if marker not in markers:
                markers.append(marker)
    return markers


def collect_path_markers(paths):
    markers = []
    for raw_path in paths:
        path = Path(raw_path)
        try:
            if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            continue
        for marker in extract_markers_from_data(data):
            if marker not in markers:
                markers.append(marker)
    return markers


def collect_error_markers(args):
    paths = []
    input_path = getattr(args, "input", None)
    if input_path:
        paths.append(input_path)
    markers_path = getattr(args, "markers_file", None)
    if markers_path:
        paths.append(markers_path)
    return collect_path_markers(paths)


def collect_argv_markers(argv):
    paths = []
    index = 0
    while index < len(argv):
        token = argv[index]
        for flag in ("--input", "--markers-file"):
            if token == flag and index + 1 < len(argv):
                paths.append(argv[index + 1])
                index += 1
                break
            if token.startswith(flag + "="):
                paths.append(token[len(flag) + 1:])
                break
        index += 1
    return collect_path_markers(paths)


def redact_message(message, markers):
    pattern = compile_marker_pattern(markers)
    if pattern is None:
        return message
    return pattern.sub(REDACTED, message)


def sanitize_candidate(candidate, markers, pattern):
    if pattern is not None:
        identifier_text = candidate["id"] + "\n" + candidate["name"]
        if pattern.search(identifier_text) is not None:
            matched = sorted({
                sha256_text(marker)
                for marker in markers
                if re.search(re.escape(marker), identifier_text, re.IGNORECASE)
            })
            return None, {
                "candidate_id": pattern.sub(REDACTED, candidate["id"]),
                "name": pattern.sub(REDACTED, candidate["name"]),
                "reason": "privacy_identifier",
                "marker_digests": matched,
            }

    def redact(value):
        if pattern is None:
            return value
        return pattern.sub(REDACTED, value)

    sanitized = {
        "id": candidate["id"],
        "name": candidate["name"],
        "scope": {
            dimension: [redact(item) for item in candidate["scope"].get(dimension, [])]
            for dimension in SCOPE_FIELDS
        },
        "triggers": [redact(item) for item in candidate["triggers"]],
        "behavior": [redact(item) for item in candidate["behavior"]],
        "steps": [redact(item) for item in candidate["steps"]],
        "dependencies": [redact(item) for item in candidate["dependencies"]],
        "examples": [
            {"id": redact(example["id"]), "ref": redact(example["ref"])}
            for example in candidate["examples"]
        ],
        "source": (
            {key: redact(value) for key, value in candidate["source"].items()}
            if candidate["source"] is not None
            else None
        ),
    }
    return sanitized, None


def decision_record(
    candidate,
    decision,
    target,
    reasons,
    *,
    separated_by=None,
    aliases_added=None,
    sources_added=0,
    examples_added=0,
    steps_added=None,
    triggers_added=None,
    behavior_added=None,
    dependencies_added=None,
):
    return {
        "candidate_id": candidate["id"],
        "name": candidate["name"],
        "decision": decision,
        "target": target,
        "reasons": list(reasons),
        "separated_by": list(separated_by or []),
        "aliases_added": list(aliases_added or []),
        "sources_added": sources_added,
        "examples_added": examples_added,
        "steps_added": list(steps_added or []),
        "triggers_added": list(triggers_added or []),
        "behavior_added": list(behavior_added or []),
        "dependencies_added": list(dependencies_added or []),
    }


def build_batch(manifest_candidates, markers):
    pattern = compile_marker_pattern(markers)
    marker_digests = sorted({sha256_text(marker) for marker in markers})
    records = []
    for candidate in sorted(manifest_candidates, key=lambda item: item["id"]):
        sanitized, rejection = sanitize_candidate(candidate, markers, pattern)
        if rejection is not None:
            decision = decision_record(
                {"id": rejection["candidate_id"], "name": rejection["name"]},
                "rejected_privacy",
                None,
                ["privacy_identifier"],
            )
            records.append({
                "kind": "rejected",
                "rejection": rejection,
                "decision": decision,
                "digest_payload": {
                    "kind": "rejected",
                    "candidate_id": rejection["candidate_id"],
                    "name": rejection["name"],
                    "reason": rejection["reason"],
                    "marker_digests": rejection["marker_digests"],
                },
            })
        else:
            records.append({
                "kind": "candidate",
                "candidate": sanitized,
                "digest_payload": {"kind": "candidate", "candidate": sanitized},
            })
    digest_payload = {
        "schema": SCHEMA,
        "marker_digests": marker_digests,
        "records": [record["digest_payload"] for record in records],
    }
    batch_sha256 = sha256_text(canonical_json(digest_payload))
    return records, marker_digests, batch_sha256


def normalize_text(value):
    text = unicodedata.normalize("NFKC", str(value))
    text = " ".join(text.split()).casefold()
    return text.rstrip(TRAILING_PUNCTUATION).strip()


def normalize_step(value):
    text = unicodedata.normalize("NFKC", str(value))
    text = " ".join(text.split())
    text = LIST_MARKER_RE.sub("", text)
    return text.casefold().rstrip(TRAILING_PUNCTUATION).strip()


def signature(entry):
    return (
        tuple(sorted({normalize_text(item) for item in entry["triggers"]})),
        tuple(sorted({normalize_text(item) for item in entry["behavior"]})),
        tuple(normalize_step(step) for step in entry["steps"]),
    )


def scope_overlap(left, right):
    for dimension in SCOPE_FIELDS:
        left_values = {normalize_text(item) for item in left.get(dimension, [])}
        right_values = {normalize_text(item) for item in right.get(dimension, [])}
        if left_values and right_values and not (left_values & right_values):
            return False
    return True


def scope_disjoint_dimensions(left, right):
    separated = []
    for dimension in SCOPE_FIELDS:
        left_values = {normalize_text(item) for item in left.get(dimension, [])}
        right_values = {normalize_text(item) for item in right.get(dimension, [])}
        if left_values and right_values and not (left_values & right_values):
            separated.append(dimension)
    return separated


def added_items(existing, incoming):
    seen = {normalize_text(item) for item in existing}
    added = []
    for item in incoming:
        key = normalize_text(item)
        if key not in seen:
            seen.add(key)
            added.append(item)
    return added


def union_text(existing, incoming):
    return list(existing) + added_items(existing, incoming)


def union_scope(existing_scope, incoming_scope):
    return {
        dimension: union_text(
            existing_scope.get(dimension, []), incoming_scope.get(dimension, [])
        )
        for dimension in SCOPE_FIELDS
    }


def merge_examples(existing, incoming):
    seen = {example["id"] for example in existing}
    merged = [dict(example) for example in existing]
    added = []
    for example in incoming:
        if example["id"] not in seen:
            seen.add(example["id"])
            merged.append(dict(example))
            added.append(example["id"])
    return merged, added


def is_subsequence(needles, haystack):
    iterator = iter(haystack)
    return all(item in iterator for item in needles)


def merge_extension_steps(existing_steps, candidate_steps):
    existing_normalized = [normalize_step(step) for step in existing_steps]
    candidate_normalized = [normalize_step(step) for step in candidate_steps]
    if not is_subsequence(existing_normalized, candidate_normalized):
        return None, []
    merged = []
    added = []
    index = 0
    for original, normalized in zip(candidate_steps, candidate_normalized):
        if index < len(existing_normalized) and normalized == existing_normalized[index]:
            merged.append(existing_steps[index])
            index += 1
        else:
            merged.append(original)
            added.append(original)
    if index != len(existing_normalized):
        return None, []
    return merged, added


def extension_result(existing, candidate):
    existing_triggers = {normalize_text(item) for item in existing["triggers"]}
    candidate_triggers = {normalize_text(item) for item in candidate["triggers"]}
    existing_behavior = {normalize_text(item) for item in existing["behavior"]}
    candidate_behavior = {normalize_text(item) for item in candidate["behavior"]}
    if not existing_triggers <= candidate_triggers:
        return None
    if not existing_behavior <= candidate_behavior:
        return None
    merged_steps, added_steps = merge_extension_steps(existing["steps"], candidate["steps"])
    if merged_steps is None:
        return None
    new_step_count = len(candidate["steps"]) - len(existing["steps"])
    new_trigger = bool(candidate_triggers - existing_triggers)
    new_behavior = bool(candidate_behavior - existing_behavior)
    if new_step_count <= 0 and not new_trigger and not new_behavior:
        return None
    return {
        "steps": merged_steps,
        "steps_added": added_steps,
        "triggers_added": added_items(existing["triggers"], candidate["triggers"]),
        "behavior_added": added_items(existing["behavior"], candidate["behavior"]),
        "dependencies_added": added_items(existing["dependencies"], candidate["dependencies"]),
    }


def source_record(candidate, digest):
    return {
        "candidate_id": candidate["id"],
        "digest": digest,
        "name": candidate["name"],
        "source": copy.deepcopy(candidate["source"]),
    }


def add_source(entry, candidate, digest):
    for source in entry["sources"]:
        if source["candidate_id"] == candidate["id"] and source["digest"] == digest:
            return 0
    entry["sources"].append(source_record(candidate, digest))
    return 1


def revision_record(
    batch_sha256,
    candidate,
    decision,
    *,
    aliases_added=None,
    sources_added=0,
    examples_added=0,
    steps_added=None,
    triggers_added=None,
    behavior_added=None,
    dependencies_added=None,
):
    return {
        "batch_sha256": batch_sha256,
        "candidate_id": candidate["id"],
        "decision": decision,
        "aliases_added": list(aliases_added or []),
        "sources_added": sources_added,
        "examples_added": examples_added,
        "steps_added": list(steps_added or []),
        "triggers_added": list(triggers_added or []),
        "behavior_added": list(behavior_added or []),
        "dependencies_added": list(dependencies_added or []),
    }


def allocate_entry_id(name, scope, existing_ids):
    if name not in existing_ids:
        return name
    suffix = sha256_text(canonical_json(scope))[:8]
    base = f"{name}--{suffix}"
    candidate = base
    counter = 2
    while candidate in existing_ids:
        candidate = f"{base}-{counter}"
        counter += 1
    return candidate


def new_entry(entry_id, candidate, digest, batch_sha256, decision):
    return {
        "schema": SCHEMA,
        "id": entry_id,
        "name": candidate["name"],
        "scope": copy.deepcopy(candidate["scope"]),
        "triggers": list(candidate["triggers"]),
        "behavior": list(candidate["behavior"]),
        "steps": list(candidate["steps"]),
        "dependencies": list(candidate["dependencies"]),
        "examples": copy.deepcopy(candidate["examples"]),
        "aliases": [],
        "sources": [source_record(candidate, digest)],
        "revisions": [revision_record(batch_sha256, candidate, decision)],
    }


def merge_into_existing(entries, entry, candidate, digest, batch_sha256, decision_name, reasons, *, alias):
    del entries
    aliases_added = []
    if alias and candidate["name"] != entry["name"] and candidate["name"] not in entry["aliases"]:
        entry["aliases"].append(candidate["name"])
        aliases_added.append(candidate["name"])
    dependencies_added = added_items(entry["dependencies"], candidate["dependencies"])
    entry["scope"] = union_scope(entry["scope"], candidate["scope"])
    entry["dependencies"] = union_text(entry["dependencies"], candidate["dependencies"])
    merged_examples, added_example_ids = merge_examples(entry["examples"], candidate["examples"])
    entry["examples"] = merged_examples
    sources_added = add_source(entry, candidate, digest)
    entry["revisions"].append(revision_record(
        batch_sha256,
        candidate,
        decision_name,
        aliases_added=aliases_added,
        sources_added=sources_added,
        examples_added=len(added_example_ids),
        dependencies_added=dependencies_added,
    ))
    decision = decision_record(
        candidate,
        decision_name,
        entry["id"],
        reasons,
        aliases_added=aliases_added,
        sources_added=sources_added,
        examples_added=len(added_example_ids),
        dependencies_added=dependencies_added,
    )
    return decision, None


def update_extension(entry, candidate, digest, batch_sha256, extension):
    aliases_added = []
    if candidate["name"] != entry["name"] and candidate["name"] not in entry["aliases"]:
        entry["aliases"].append(candidate["name"])
        aliases_added.append(candidate["name"])
    merged_examples, added_example_ids = merge_examples(entry["examples"], candidate["examples"])
    entry["steps"] = extension["steps"]
    entry["triggers"] = union_text(entry["triggers"], candidate["triggers"])
    entry["behavior"] = union_text(entry["behavior"], candidate["behavior"])
    entry["dependencies"] = union_text(entry["dependencies"], candidate["dependencies"])
    entry["scope"] = union_scope(entry["scope"], candidate["scope"])
    entry["examples"] = merged_examples
    sources_added = add_source(entry, candidate, digest)
    entry["revisions"].append(revision_record(
        batch_sha256,
        candidate,
        "updated_extension",
        aliases_added=aliases_added,
        sources_added=sources_added,
        examples_added=len(added_example_ids),
        steps_added=extension["steps_added"],
        triggers_added=extension["triggers_added"],
        behavior_added=extension["behavior_added"],
        dependencies_added=extension["dependencies_added"],
    ))
    decision = decision_record(
        candidate,
        "updated_extension",
        entry["id"],
        ["extension_of_existing_steps"],
        aliases_added=aliases_added,
        sources_added=sources_added,
        examples_added=len(added_example_ids),
        steps_added=extension["steps_added"],
        triggers_added=extension["triggers_added"],
        behavior_added=extension["behavior_added"],
        dependencies_added=extension["dependencies_added"],
    )
    return decision, None


def build_conflict(entry, candidate):
    differences = {
        "triggers_added": added_items(entry["triggers"], candidate["triggers"]),
        "behavior_added": added_items(entry["behavior"], candidate["behavior"]),
        "steps_added": added_items(entry["steps"], candidate["steps"]),
        "steps_missing_from_candidate": added_items(candidate["steps"], entry["steps"]),
        "dependencies_added": added_items(entry["dependencies"], candidate["dependencies"]),
        "dependencies_missing_from_candidate": added_items(candidate["dependencies"], entry["dependencies"]),
    }
    return {
        "candidate_id": candidate["id"],
        "name": candidate["name"],
        "target": entry["id"],
        "reason": "same_name_overlapping_scope",
        "differences": differences,
        "candidate": copy.deepcopy(candidate),
    }


def apply_candidate(entries, candidate, digest, batch_sha256):
    name = candidate["name"]
    candidate_signature = signature(candidate)
    same_name = sorted(
        (entry for entry in entries.values() if entry["name"] == name),
        key=lambda item: item["id"],
    )
    if same_name:
        exact = [entry for entry in same_name if signature(entry) == candidate_signature]
        if exact:
            return merge_into_existing(
                entries, exact[0], candidate, digest, batch_sha256,
                "merged_duplicate", ["same_name_same_meaning"], alias=False,
            )
        overlapping = [
            entry for entry in same_name if scope_overlap(entry["scope"], candidate["scope"])
        ]
        if overlapping:
            for entry in overlapping:
                extension = extension_result(entry, candidate)
                if extension is not None:
                    return update_extension(entry, candidate, digest, batch_sha256, extension)
            entry = overlapping[0]
            decision = decision_record(
                candidate,
                "conflict_preserved",
                entry["id"],
                ["same_name_overlapping_scope"],
            )
            return decision, build_conflict(entry, candidate)
        entry_id = allocate_entry_id(name, candidate["scope"], set(entries))
        entries[entry_id] = new_entry(entry_id, candidate, digest, batch_sha256, "kept_separate")
        decision = decision_record(
            candidate,
            "kept_separate",
            entry_id,
            ["same_name_disjoint_scope"],
            separated_by=scope_disjoint_dimensions(candidate["scope"], same_name[0]["scope"]),
            sources_added=1,
            examples_added=len(candidate["examples"]),
            steps_added=list(candidate["steps"]),
            triggers_added=list(candidate["triggers"]),
            behavior_added=list(candidate["behavior"]),
            dependencies_added=list(candidate["dependencies"]),
        )
        return decision, None

    synonyms = sorted(
        (entry for entry in entries.values() if signature(entry) == candidate_signature),
        key=lambda item: item["id"],
    )
    if synonyms:
        return merge_into_existing(
            entries, synonyms[0], candidate, digest, batch_sha256,
            "merged_synonym", ["same_signature_different_name"], alias=True,
        )

    extension_matches = []
    for entry in sorted(entries.values(), key=lambda item: item["id"]):
        extension = extension_result(entry, candidate)
        if extension is not None:
            extension_matches.append((entry, extension))
    if extension_matches:
        extension_matches.sort(key=lambda pair: (-len(pair[0]["steps"]), pair[0]["id"]))
        best_entry, best_extension = extension_matches[0]
        return update_extension(best_entry, candidate, digest, batch_sha256, best_extension)

    entry_id = allocate_entry_id(name, candidate["scope"], set(entries))
    entries[entry_id] = new_entry(entry_id, candidate, digest, batch_sha256, "created")
    decision = decision_record(
        candidate,
        "created",
        entry_id,
        ["no_existing_match"],
        sources_added=1,
        examples_added=len(candidate["examples"]),
        steps_added=list(candidate["steps"]),
        triggers_added=list(candidate["triggers"]),
        behavior_added=list(candidate["behavior"]),
        dependencies_added=list(candidate["dependencies"]),
    )
    return decision, None


def plan_batch(entries, records, batch_sha256):
    after = copy.deepcopy(entries)
    decisions = []
    conflicts = []
    rejections = []
    for record in records:
        if record["kind"] == "rejected":
            rejections.append(copy.deepcopy(record["rejection"]))
            decisions.append(copy.deepcopy(record["decision"]))
            continue
        candidate = record["candidate"]
        digest = sha256_text(canonical_json(candidate))
        decision, conflict = apply_candidate(after, candidate, digest, batch_sha256)
        decisions.append(decision)
        if conflict is not None:
            conflicts.append(conflict)
    decisions.sort(key=lambda item: item["candidate_id"])
    conflicts.sort(key=lambda item: item["candidate_id"])
    rejections.sort(key=lambda item: item["candidate_id"])
    return after, decisions, conflicts, rejections


def entry_summary(entry):
    return {
        "id": entry["id"],
        "name": entry["name"],
        "scope": copy.deepcopy(entry["scope"]),
        "triggers": list(entry["triggers"]),
        "behavior": list(entry["behavior"]),
        "steps": list(entry["steps"]),
        "dependencies": list(entry["dependencies"]),
        "aliases": list(entry["aliases"]),
        "example_ids": [example["id"] for example in entry["examples"]],
        "source_count": len(entry["sources"]),
    }


def entry_fingerprint(entry):
    content = {
        key: entry[key]
        for key in ("name", "scope", "triggers", "behavior", "steps", "dependencies", "aliases", "examples")
    }
    return sha256_text(canonical_json(content))


def empty_diff():
    return {
        "name_changed": False,
        "scope_added": {dimension: [] for dimension in SCOPE_FIELDS},
        "triggers_added": [],
        "behavior_added": [],
        "steps_added": [],
        "dependencies_added": [],
        "aliases_added": [],
        "examples_added": [],
        "sources_added": 0,
    }


def diff_changed(diff):
    return bool(
        diff["name_changed"]
        or any(diff["scope_added"].values())
        or diff["triggers_added"]
        or diff["behavior_added"]
        or diff["steps_added"]
        or diff["dependencies_added"]
        or diff["aliases_added"]
        or diff["examples_added"]
        or diff["sources_added"]
    )


def diff_entry_pair(before, after):
    diff = empty_diff()
    diff["name_changed"] = before["name"] != after["name"]
    for dimension in SCOPE_FIELDS:
        diff["scope_added"][dimension] = added_items(
            before["scope"].get(dimension, []), after["scope"].get(dimension, [])
        )
    diff["triggers_added"] = added_items(before["triggers"], after["triggers"])
    diff["behavior_added"] = added_items(before["behavior"], after["behavior"])
    diff["steps_added"] = added_items(before["steps"], after["steps"])
    diff["dependencies_added"] = added_items(before["dependencies"], after["dependencies"])
    diff["aliases_added"] = added_items(before["aliases"], after["aliases"])
    before_example_ids = {example["id"] for example in before["examples"]}
    diff["examples_added"] = [
        example["id"] for example in after["examples"] if example["id"] not in before_example_ids
    ]
    diff["sources_added"] = max(0, len(after["sources"]) - len(before["sources"]))

    lost = []
    if before["name"] != after["name"]:
        lost.append(f"name:{before['name']}")
    for dimension in SCOPE_FIELDS:
        after_values = {normalize_text(item) for item in after["scope"].get(dimension, [])}
        for item in before["scope"].get(dimension, []):
            if normalize_text(item) not in after_values:
                lost.append(f"scope.{dimension}:{item}")
    for field, label in (
        ("triggers", "trigger"),
        ("behavior", "behavior"),
        ("dependencies", "dependency"),
        ("aliases", "alias"),
    ):
        after_values = {normalize_text(item) for item in after[field]}
        for item in before[field]:
            if normalize_text(item) not in after_values:
                lost.append(f"{label}:{item}")
    before_steps = [normalize_step(step) for step in before["steps"]]
    after_steps = [normalize_step(step) for step in after["steps"]]
    if not is_subsequence(before_steps, after_steps):
        after_step_set = set(after_steps)
        missing = [
            step for step, normalized in zip(before["steps"], before_steps)
            if normalized not in after_step_set
        ]
        if missing:
            lost.extend(f"step:{step}" for step in missing)
        else:
            lost.append("steps_order")
    after_examples = {example["id"]: example["ref"] for example in after["examples"]}
    for example in before["examples"]:
        if after_examples.get(example["id"]) != example["ref"]:
            lost.append(f"example:{example['id']}")
    change = "updated" if (diff_changed(diff) or lost) else "unchanged"
    return {
        "id": after["id"],
        "change": change,
        "preserved": not lost,
        "lost": lost,
        "diff": diff,
    }


def diff_catalogs(before, after):
    before_summary = {entry_id: entry_summary(before[entry_id]) for entry_id in sorted(before)}
    after_summary = {entry_id: entry_summary(after[entry_id]) for entry_id in sorted(after)}
    diffs = []
    all_preserved = True
    for entry_id in sorted(set(before) | set(after)):
        if entry_id not in before:
            entry = after[entry_id]
            diff = empty_diff()
            diff["scope_added"] = copy.deepcopy(entry["scope"])
            diff["triggers_added"] = list(entry["triggers"])
            diff["behavior_added"] = list(entry["behavior"])
            diff["steps_added"] = list(entry["steps"])
            diff["dependencies_added"] = list(entry["dependencies"])
            diff["aliases_added"] = list(entry["aliases"])
            diff["examples_added"] = [example["id"] for example in entry["examples"]]
            diff["sources_added"] = len(entry["sources"])
            diffs.append({
                "id": entry_id,
                "change": "created",
                "preserved": True,
                "lost": [],
                "diff": diff,
            })
        elif entry_id not in after:
            all_preserved = False
            diffs.append({
                "id": entry_id,
                "change": "removed",
                "preserved": False,
                "lost": ["entry"],
                "diff": empty_diff(),
            })
        else:
            item = diff_entry_pair(before[entry_id], after[entry_id])
            if not item["preserved"]:
                all_preserved = False
            diffs.append(item)
    return {
        "before": before_summary,
        "after": after_summary,
        "entries": diffs,
        "capabilities_preserved": all_preserved,
    }


def build_reuse(decisions, entries_after):
    counts = Counter(item["decision"] for item in decisions)
    merged = counts["merged_synonym"] + counts["merged_duplicate"]
    updated = counts["updated_extension"]
    created = counts["created"]
    kept_separate = counts["kept_separate"]
    conflicts = counts["conflict_preserved"]
    rejected = counts["rejected_privacy"]
    candidates = len(decisions)
    duplicate_candidates = merged + updated
    duplicate_rate = (duplicate_candidates / candidates) if candidates else 0.0
    old_example_refs = sorted({
        example["id"]
        for entry in entries_after.values()
        for example in entry["examples"]
    })
    examples_retained = sum(len(entry["examples"]) for entry in entries_after.values())
    return {
        "candidates": candidates,
        "created": created,
        "merged": merged,
        "updated": updated,
        "kept_separate": kept_separate,
        "conflicts": conflicts,
        "rejected": rejected,
        "duplicate_candidates": duplicate_candidates,
        "duplicate_rate": duplicate_rate,
        "examples_retained": examples_retained,
        "old_example_refs": old_example_refs,
        "offline_rework_estimate": {
            "basis": ESTIMATE_BASIS,
            "unit_minutes": ESTIMATE_UNIT_MINUTES,
            "units": duplicate_candidates,
            "estimated_minutes_saved": duplicate_candidates * ESTIMATE_UNIT_MINUTES,
        },
    }


def entries_sha256(entries):
    return sha256_text(canonical_json({
        entry_id: entries[entry_id] for entry_id in sorted(entries)
    }))


def ledger_sha256(ledger):
    return sha256_text(pretty_json(ledger))


def ensure_output_privacy(after_entries, report, markers):
    if scan_text_for_markers(canonical_json(after_entries) + canonical_json(report), markers):
        raise DedupError("privacy scan failed: generated output would contain a sensitive marker")


def execute_plan(store, manifest_path):
    markers, candidates = load_manifest(manifest_path)
    entries, _ledger = load_store(store, allow_missing=True)
    records, marker_digests, batch_sha256 = build_batch(candidates, markers)
    before = copy.deepcopy(entries)
    after, decisions, conflicts, rejections = plan_batch(entries, records, batch_sha256)
    diff = diff_catalogs(before, after)
    reuse = build_reuse(decisions, after)
    exit_code = 1 if (conflicts or rejections) else 0
    report = {
        "schema": SCHEMA,
        "mode": "plan",
        "ok": exit_code == 0,
        "exit_code": exit_code,
        "batch_sha256": batch_sha256,
        "marker_digests": marker_digests,
        "decisions": decisions,
        "conflicts": conflicts,
        "rejections": rejections,
        "catalog_diff": diff,
        "reuse": reuse,
        "state_sha256": entries_sha256(after),
    }
    ensure_output_privacy(after, report, markers)
    return report, exit_code


def write_store(store, entries, ledger, batch_sha256, marker_digests, report):
    store = Path(store)
    entries_dir = store / "entries"
    entries_dir.mkdir(parents=True, exist_ok=True)
    for entry_id in sorted(entries):
        write_if_changed(entries_dir / f"{entry_id}.json", pretty_json(entries[entry_id]))
    ledger["schema"] = SCHEMA
    ledger["batches"][batch_sha256] = {
        "batch_sha256": batch_sha256,
        "marker_digests": list(marker_digests),
        "report": report,
    }
    write_if_changed(store / "ledger.json", pretty_json(ledger))


def execute_apply(store, manifest_path, report_path, as_json):
    markers, candidates = load_manifest(manifest_path)
    store = Path(store)
    entries, ledger = load_store(store, allow_missing=True)
    if report_path is not None:
        report_path = Path(report_path)
        require(not report_path.is_dir(), "report path must be a file")
    records, marker_digests, batch_sha256 = build_batch(candidates, markers)
    existing_batch = ledger["batches"].get(batch_sha256)
    if existing_batch is not None:
        report = existing_batch["report"]
        output = encode_output(render_report("apply", report, as_json))
        if report_path is not None:
            write_if_changed(report_path, pretty_json(report))
        return output, report["exit_code"]
    before = copy.deepcopy(entries)
    after, decisions, conflicts, rejections = plan_batch(entries, records, batch_sha256)
    diff = diff_catalogs(before, after)
    reuse = build_reuse(decisions, after)
    exit_code = 1 if (conflicts or rejections) else 0
    report = {
        "schema": SCHEMA,
        "mode": "apply",
        "ok": exit_code == 0,
        "exit_code": exit_code,
        "batch_sha256": batch_sha256,
        "marker_digests": marker_digests,
        "decisions": decisions,
        "conflicts": conflicts,
        "rejections": rejections,
        "catalog_diff": diff,
        "reuse": reuse,
        "state_sha256": entries_sha256(after),
    }
    ensure_output_privacy(after, report, markers)
    output = encode_output(render_report("apply", report, as_json))
    write_store(store, after, ledger, batch_sha256, marker_digests, report)
    if report_path is not None:
        write_if_changed(report_path, pretty_json(report))
    return output, exit_code


def execute_status(store):
    entries, ledger = load_store(store, allow_missing=False)
    batches = ledger["batches"]
    conflicts = []
    for batch_sha256 in sorted(batches):
        for conflict in batches[batch_sha256]["report"].get("conflicts", []):
            item = copy.deepcopy(conflict)
            item["batch_sha256"] = batch_sha256
            conflicts.append(item)
    conflicts.sort(key=lambda item: (item["batch_sha256"], item["candidate_id"]))
    totals = {
        key: 0
        for key in (
            "candidates", "created", "merged", "updated", "kept_separate",
            "conflicts", "rejected", "duplicate_candidates",
        )
    }
    for batch_sha256 in sorted(batches):
        reuse = batches[batch_sha256]["report"].get("reuse", {})
        for key in totals:
            totals[key] += int(reuse.get(key, 0))
    total_candidates = totals["candidates"]
    aggregate = dict(totals)
    aggregate["batches"] = len(batches)
    aggregate["duplicate_rate"] = (
        (totals["duplicate_candidates"] / total_candidates) if total_candidates else 0.0
    )
    aggregate["offline_rework_estimate"] = {
        "basis": ESTIMATE_BASIS,
        "unit_minutes": ESTIMATE_UNIT_MINUTES,
        "units": totals["duplicate_candidates"],
        "estimated_minutes_saved": totals["duplicate_candidates"] * ESTIMATE_UNIT_MINUTES,
    }
    status_entries = []
    for entry_id in sorted(entries):
        summary = entry_summary(entries[entry_id])
        summary["fingerprint"] = entry_fingerprint(entries[entry_id])
        status_entries.append(summary)
    ok = not conflicts
    report = {
        "schema": SCHEMA,
        "ok": ok,
        "entries": status_entries,
        "conflicts": conflicts,
        "reuse": aggregate,
        "state_sha256": entries_sha256(entries),
        "ledger_sha256": ledger_sha256(ledger),
    }
    return report, (0 if ok else 1)


def load_markers_file(path):
    data = load_json_file(path, "markers file")
    if isinstance(data, list):
        markers = validate_markers(data)
    elif isinstance(data, dict) and "sensitive_markers" in data:
        markers = validate_markers(data["sensitive_markers"])
    else:
        raise DedupError("markers file must be a JSON string list or an object with sensitive_markers")
    require(len(markers) > 0, "markers file must contain at least one marker")
    return markers


def execute_scan(directory, markers_path):
    directory = Path(directory)
    require(directory.is_dir(), "scan directory is missing")
    markers = load_markers_file(markers_path)
    matches = {}
    scanned_files = 0
    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        scanned_files += 1
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise DedupError(f"cannot read file in scan directory: {exc}") from None
        relative = path.relative_to(directory).as_posix()
        for marker in markers:
            if re.search(re.escape(marker), text, re.IGNORECASE) is not None:
                matches[(relative, sha256_text(marker))] = {
                    "path": relative,
                    "marker_sha256": sha256_text(marker),
                }
    ordered_matches = [matches[key] for key in sorted(matches)]
    report = {
        "schema": SCHEMA,
        "ok": not ordered_matches,
        "clean": not ordered_matches,
        "markers_checked": len(markers),
        "scanned_files": scanned_files,
        "matches": ordered_matches,
    }
    return report, (0 if not ordered_matches else 1)


def format_plan_apply(report):
    lines = [
        f"mode: {report['mode']}",
        f"ok: {str(report['ok']).lower()}",
        f"batch: {report['batch_sha256']}",
    ]
    for item in report["decisions"]:
        target = item["target"] if item["target"] is not None else "-"
        lines.append(f"decision {item['candidate_id']}: {item['decision']} -> {target}")
    reuse = report["reuse"]
    lines.extend([
        f"candidates: {reuse['candidates']}",
        f"conflicts: {reuse['conflicts']}",
        f"rejected: {reuse['rejected']}",
        f"duplicate_rate: {reuse['duplicate_rate']:.4f}",
        f"state: {report['state_sha256']}",
    ])
    return "\n".join(lines) + "\n"


def format_status(report):
    lines = [f"ok: {str(report['ok']).lower()}", f"entries: {len(report['entries'])}"]
    for entry in report["entries"]:
        lines.append(
            f"entry {entry['id']}: name={entry['name']} "
            f"steps={len(entry['steps'])} sources={entry['source_count']}"
        )
    lines.extend([
        f"conflicts: {len(report['conflicts'])}",
        f"batches: {report['reuse']['batches']}",
        f"state: {report['state_sha256']}",
    ])
    return "\n".join(lines) + "\n"


def format_scan(report):
    lines = [
        f"clean: {str(report['clean']).lower()}",
        f"matches: {len(report['matches'])}",
        f"scanned_files: {report['scanned_files']}",
    ]
    return "\n".join(lines) + "\n"


def render_report(command, report, as_json):
    if as_json:
        return pretty_json(report)
    if command in ("plan", "apply"):
        return format_plan_apply(report)
    if command == "status":
        return format_status(report)
    return format_scan(report)


class DedupArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise DedupError(f"usage error: {message}")


def build_parser():
    parser = DedupArgumentParser(
        prog="skills_dedup.py",
        description="Offline dedup, merge and update kernel for ADMIT-02.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    plan_parser = subparsers.add_parser("plan", help="Preview decisions without writing")
    plan_parser.add_argument("--store", required=True)
    plan_parser.add_argument("--input", required=True)
    plan_parser.add_argument("--json", action="store_true")

    apply_parser = subparsers.add_parser("apply", help="Apply a manifest to the store")
    apply_parser.add_argument("--store", required=True)
    apply_parser.add_argument("--input", required=True)
    apply_parser.add_argument("--report")
    apply_parser.add_argument("--json", action="store_true")

    status_parser = subparsers.add_parser("status", help="Show store state")
    status_parser.add_argument("--store", required=True)
    status_parser.add_argument("--json", action="store_true")

    scan_parser = subparsers.add_parser("scan", help="Scan a directory for sensitive markers")
    scan_parser.add_argument("--dir", required=True)
    scan_parser.add_argument("--markers-file", required=True)
    scan_parser.add_argument("--json", action="store_true")
    return parser


def emit_error(message, as_json):
    write_bytes(sys.stderr, f"error: {message}\n".encode("utf-8", errors="replace"))
    if as_json:
        payload = pretty_json({
            "schema": SCHEMA,
            "ok": False,
            "error": {"code": 2, "message": message},
        })
        write_bytes(sys.stdout, payload.encode("utf-8", errors="replace"))


def main(argv=None):
    configure_standard_streams()
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    error_markers = collect_argv_markers(argv)
    try:
        parser = build_parser()
        args = parser.parse_args(argv)
        as_json = bool(getattr(args, "json", False)) or as_json
        for marker in collect_error_markers(args):
            if marker not in error_markers:
                error_markers.append(marker)
        if args.command == "plan":
            report, code = execute_plan(Path(args.store), Path(args.input))
            output = encode_output(render_report("plan", report, as_json))
        elif args.command == "apply":
            report_path = Path(args.report) if args.report else None
            output, code = execute_apply(
                Path(args.store), Path(args.input), report_path, as_json
            )
        elif args.command == "status":
            report, code = execute_status(Path(args.store))
            output = encode_output(render_report("status", report, as_json))
        else:
            report, code = execute_scan(Path(args.dir), Path(args.markers_file))
            output = encode_output(render_report("scan", report, as_json))
        write_bytes(sys.stdout, output)
        return code
    except DedupError as exc:
        emit_error(redact_message(str(exc), error_markers), as_json)
        return 2
    except (OSError, UnicodeError) as exc:
        emit_error(redact_message(f"input or store error: {exc}", error_markers), as_json)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
