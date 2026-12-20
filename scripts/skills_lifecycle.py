#!/usr/bin/env python3
"""Offline lifecycle governance kernel for skills (ADMIT-03 and LOOP-02..04).

The tool is self-contained and deterministic. It works only on explicit JSON
inputs and a local JSON state file; it does not read real user directories,
open network connections, inspect real sessions, or change real installations.
All examples and tests use synthetic data.
"""

from __future__ import annotations

import argparse
import copy
from datetime import date, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

SCHEMA = 1
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._+-]{0,63}$")
FINGERPRINT_RE = re.compile(r"^[0-9a-f]{64}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

OUTCOMES = frozenset({"pass", "fail", "unknown"})
SAMPLE_KINDS = frozenset({"original_failure", "existing", "neighbor"})
REVIEW_RESULTS = frozenset({"pass", "fail"})
SKILL_STATUSES = frozenset({"active", "paused", "retired", "merged"})
VERSION_STATUSES = frozenset({"verified", "superseded", "paused", "retired", "merged"})
RETIRE_REASONS = frozenset({"duplicate", "ineffective", "invalidated"})
PROPOSALS = frozenset({"keep", "merge", "retire"})
FIELD_MODES = frozenset({"offline_replay", "field"})
REGRESS_SOURCES = frozenset({"field_failure", "regression"})

CONDITION_KEYS = (
    "task",
    "acceptance_criteria",
    "client",
    "model",
    "permissions",
    "initial_data",
)

# Conservative markers for synthetic privacy checks. Matching inputs are rejected
# before any state write and the matched value is never echoed.
SENSITIVE_PATTERNS = (
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("credential", re.compile(r"(?i)\b(?:password|passwd|secret|api[_-]?key|token)\s*[:=]\s*\S+")),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("bearer", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._-]{8,}")),
    (
        "home_path",
        re.compile(
            r"(?i)(?:"
            r"[A-Za-z]:[\\/]Users[\\/][^\\/\s\"']+"
            r"|/(?:home|Users)/[^/\s\"']+"
            r"|%USERPROFILE%(?:[\\/][^\s\"']*)?"
            r"|(?:\$HOME|\$\{HOME\})(?:[\\/][^\s\"']*)?"
            r"|(?:^|[\s\"'(:=])~[\\/][^\s\"']+"
            r")"
        ),
    ),
)


class InputError(Exception):
    """Input or state validation failure. Exit code 2, zero state writes."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class BlockedError(Exception):
    """Business rule block or conflict. Exit code 1, no state mutation."""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}

    def payload(self, command: str | None) -> dict:
        result = {
            "ok": False,
            "command": command,
            "exit_code": 1,
            "verdict": "blocked",
            "code": self.code,
            "message": str(self),
            "violations": [{"code": self.code, "message": str(self)}],
        }
        result.update(copy.deepcopy(self.details))
        return result


class LifecycleParser(argparse.ArgumentParser):
    """Argument parser that reports usage errors through the common error path."""

    def error(self, message: str):
        raise InputError("usage", message)


def configure_utf8_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="backslashreplace")
        except (AttributeError, OSError, ValueError):
            pass


def _expect_keys(value, path: str, required, optional=()) -> dict:
    if not isinstance(value, dict):
        raise InputError("invalid_type", f"{path} must be an object")
    allowed = set(required) | set(optional)
    for key in required:
        if key not in value:
            raise InputError("missing_field", f"{path}.{key} is required")
    for key in value:
        if key not in allowed:
            raise InputError("unknown_field", f"{path}.{key} is not allowed")
    return value


def _string(value, path: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise InputError("invalid_type", f"{path} must be a string")
    if not allow_empty and not value.strip():
        raise InputError("invalid_value", f"{path} must not be empty")
    return value


def _boolean(value, path: str) -> bool:
    if not isinstance(value, bool):
        raise InputError("invalid_type", f"{path} must be a boolean")
    return value


def _integer(value, path: str, minimum: int | None = None) -> int:
    if type(value) is not int:
        raise InputError("invalid_type", f"{path} must be an integer")
    if minimum is not None and value < minimum:
        raise InputError("invalid_value", f"{path} must be >= {minimum}")
    return value


def _list(value, path: str) -> list:
    if not isinstance(value, list):
        raise InputError("invalid_type", f"{path} must be a list")
    return value


def _enum(value, allowed, path: str) -> str:
    if not isinstance(value, str):
        raise InputError("invalid_type", f"{path} must be a string")
    if value not in allowed:
        raise InputError("invalid_value", f"{path} must be one of: {', '.join(sorted(allowed))}")
    return value


def _name(value, path: str) -> str:
    text = _string(value, path)
    if not NAME_RE.fullmatch(text):
        raise InputError("invalid_value", f"{path} must be a lowercase hyphenated name")
    return text


def _version(value, path: str) -> str:
    text = _string(value, path)
    if not VERSION_RE.fullmatch(text):
        raise InputError("invalid_value", f"{path} must be a valid version label")
    return text


def _fingerprint(value, path: str) -> str:
    text = _string(value, path)
    if not FINGERPRINT_RE.fullmatch(text):
        raise InputError("invalid_value", f"{path} must be a 64-character lowercase SHA-256 digest")
    return text


def _date(value, path: str) -> tuple[str, date]:
    text = _string(value, path)
    if not DATE_RE.fullmatch(text):
        raise InputError("invalid_value", f"{path} must use YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(text)
    except ValueError as exc:
        raise InputError("invalid_value", f"{path} must be a valid date") from exc
    return text, parsed


def _string_list(value, path: str) -> list[str]:
    items = _list(value, path)
    if not items:
        raise InputError("invalid_value", f"{path} must not be empty")
    return [_string(item, f"{path}[{index}]") for index, item in enumerate(items)]


def _conditions(value, path: str) -> dict:
    _expect_keys(value, path, CONDITION_KEYS, ("irreversible",))
    normalized = {key: _string(value[key], f"{path}.{key}") for key in CONDITION_KEYS}
    normalized["irreversible"] = _boolean(value.get("irreversible", False), f"{path}.irreversible")
    return normalized


def _review(value, path: str) -> dict:
    _expect_keys(value, path, ("result", "reviewer"), ("note",))
    normalized = {
        "result": _enum(value["result"], REVIEW_RESULTS, f"{path}.result"),
        "reviewer": _string(value["reviewer"], f"{path}.reviewer"),
    }
    if "note" in value:
        normalized["note"] = _string(value["note"], f"{path}.note", allow_empty=True)
    return normalized


def _candidate(value, path: str) -> dict:
    _expect_keys(value, path, ("version", "fingerprint"))
    return {
        "version": _version(value["version"], f"{path}.version"),
        "fingerprint": _fingerprint(value["fingerprint"], f"{path}.fingerprint"),
    }


def scan_sensitive(value, path: str = "", findings: list | None = None) -> list[tuple[str, str]]:
    if findings is None:
        findings = []
    if isinstance(value, str):
        for label, pattern in SENSITIVE_PATTERNS:
            if pattern.search(value):
                findings.append((path or "input", label))
                break
    elif isinstance(value, dict):
        for index, key in enumerate(sorted(value, key=str)):
            child = f"{path}.<key#{index}>" if path else f"<key#{index}>"
            if isinstance(key, str):
                scan_sensitive(key, child, findings)
            scan_sensitive(value[key], child, findings)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            child = f"{path}[{index}]" if path else f"[{index}]"
            scan_sensitive(item, child, findings)
    return findings


def assert_no_sensitive(payload) -> None:
    findings = scan_sensitive(payload)
    if findings:
        path, label = findings[0]
        raise InputError("sensitive_marker", f"sensitive marker detected at {path} ({label})")


def canonical_sha256(value) -> str:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def new_state() -> dict:
    return {
        "schema": SCHEMA,
        "skills": {},
        "evaluations": [],
        "distributions": [],
        "issues": [],
        "recurrences": [],
        "decisions": [],
    }


def validate_state(state) -> None:
    if not isinstance(state, dict):
        raise InputError("invalid_state", "state must be a JSON object")
    if type(state.get("schema")) is not int or state["schema"] != SCHEMA:
        raise InputError("invalid_state", "state schema must be 1")
    if not isinstance(state.get("skills"), dict):
        raise InputError("invalid_state", "state field skills must be an object")
    for key in ("evaluations", "distributions", "issues", "recurrences", "decisions"):
        if not isinstance(state.get(key), list):
            raise InputError("invalid_state", f"state field {key} must be a list")
    required_skill_fields = (
        "name",
        "owner",
        "status",
        "effective_version",
        "verified_version",
        "trigger_boundary",
        "positive_examples",
        "negative_examples",
        "review_cycle_days",
        "last_reviewed",
        "next_review_due",
        "invalidation_conditions",
        "executable_validation",
        "versions",
        "version_sequence",
        "usage",
        "overlap_with",
        "merge_target",
        "retired_reason",
    )
    for name, skill in state["skills"].items():
        if not isinstance(name, str) or not isinstance(skill, dict):
            raise InputError("invalid_state", "each skill entry must be an object keyed by name")
        for field in required_skill_fields:
            if field not in skill:
                raise InputError("invalid_state", f"skill {name} is missing field {field}")
        if skill["name"] != name:
            raise InputError("invalid_state", f"skill {name} name field does not match its key")
        if skill["status"] not in SKILL_STATUSES:
            raise InputError("invalid_state", f"skill {name} has an invalid status")
        versions = skill["versions"]
        if not isinstance(versions, dict) or not versions:
            raise InputError("invalid_state", f"skill {name} versions must be a non-empty object")
        for version_name, version in versions.items():
            if not isinstance(version, dict):
                raise InputError("invalid_state", f"skill {name} version {version_name} must be an object")
            for field in ("version", "fingerprint", "status", "sequence"):
                if field not in version:
                    raise InputError("invalid_state", f"skill {name} version {version_name} is missing {field}")
            if version["status"] not in VERSION_STATUSES:
                raise InputError("invalid_state", f"skill {name} version {version_name} has an invalid status")
        effective = skill["effective_version"]
        if effective is not None and effective not in versions:
            raise InputError("invalid_state", f"skill {name} effective_version is not in versions")
        verified = skill["verified_version"]
        if verified is not None and verified not in versions:
            raise InputError("invalid_state", f"skill {name} verified_version is not in versions")


def load_state(path_text: str, allow_missing: bool = False) -> dict:
    path = Path(path_text)
    if not path.is_file():
        if allow_missing:
            return new_state()
        raise InputError("state_missing", f"state file not found: {path.name}")
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise InputError("state_unreadable", f"cannot read state file: {path.name}") from exc
    try:
        state = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InputError(
            "invalid_state",
            f"invalid JSON in state file {path.name} at line {exc.lineno} column {exc.colno}",
        ) from exc
    validate_state(state)
    return state


def save_state(path_text: str, state: dict) -> None:
    path = Path(path_text)
    text = json.dumps(state, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
            os.replace(temp_name, path)
        except BaseException:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise
    except OSError as exc:
        raise InputError("state_write_failed", f"cannot write state file: {path.name}") from exc


def load_input(path_text: str):
    if path_text == "-":
        buffer = getattr(sys.stdin, "buffer", None)
        if buffer is None:
            raw = sys.stdin.read()
        else:
            try:
                data = buffer.read()
            except OSError as exc:
                raise InputError("input_unreadable", "cannot read stdin") from exc
            try:
                raw = data.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise InputError(
                    "input_unreadable", f"stdin is not valid UTF-8 at byte {exc.start}"
                ) from exc
    else:
        path = Path(path_text)
        try:
            raw = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise InputError("input_unreadable", f"cannot read input file: {path.name}") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InputError(
            "invalid_json",
            f"invalid JSON input at line {exc.lineno} column {exc.colno}: {exc.msg}",
        ) from exc


def handle_evaluate(state: dict, payload) -> tuple[int, dict]:
    _expect_keys(payload, "input", ("skill", "samples_version", "samples", "review", "candidate"))
    skill_name = _name(payload["skill"], "skill")
    samples_version = _string(payload["samples_version"], "samples_version")
    raw_samples = _list(payload["samples"], "samples")
    if not raw_samples:
        raise InputError("invalid_value", "samples must not be empty")
    samples = []
    seen = set()
    for index, raw in enumerate(raw_samples):
        path = f"samples[{index}]"
        _expect_keys(raw, path, ("id", "kind", "base", "candidate"), ("note",))
        sample_id = _string(raw["id"], f"{path}.id")
        if sample_id in seen:
            raise InputError("duplicate_sample", f"{path}.id: duplicate sample id {sample_id}")
        seen.add(sample_id)
        item = {
            "id": sample_id,
            "kind": _enum(raw["kind"], SAMPLE_KINDS, f"{path}.kind"),
            "base": _enum(raw["base"], OUTCOMES, f"{path}.base"),
            "candidate": _enum(raw["candidate"], OUTCOMES, f"{path}.candidate"),
        }
        if "note" in raw:
            item["note"] = _string(raw["note"], f"{path}.note", allow_empty=True)
        samples.append(item)
    review = _review(payload["review"], "review")
    candidate = _candidate(payload["candidate"], "candidate")

    if skill_name not in state["skills"]:
        raise BlockedError("unknown_skill", f"unknown skill: {skill_name}")
    skill = state["skills"][skill_name]
    if skill["status"] in {"retired", "merged"}:
        raise BlockedError("skill_not_active", f"skill is {skill['status']}: {skill_name}")
    if candidate["version"] == skill["effective_version"]:
        raise BlockedError("candidate_version_conflict", "candidate version matches the effective version")
    existing = skill["versions"].get(candidate["version"])
    if existing is not None and existing["status"] != "paused":
        raise BlockedError("candidate_version_conflict", "candidate version already exists in version history")

    fixed = []
    preserved = []
    not_fixed = []
    unobserved = []
    regressions = []
    violations = []
    for sample in samples:
        sample_id = sample["id"]
        kind = sample["kind"]
        base = sample["base"]
        cand = sample["candidate"]
        if base == "unknown" or cand == "unknown":
            unobserved.append({"sample": sample_id, "reason": "unobserved_sample"})
            violations.append({
                "code": "unobserved_sample",
                "sample": sample_id,
                "detail": f"base {base} -> candidate {cand}",
            })
            continue
        if base == "pass" and cand == "fail":
            if kind == "neighbor":
                reason = "neighbor_misused"
            elif kind == "existing":
                reason = "existing_regression"
            else:
                reason = "regression"
            regressions.append({
                "sample": sample_id,
                "kind": kind,
                "reason": reason,
                "base": base,
                "candidate": cand,
            })
            violations.append({
                "code": reason,
                "sample": sample_id,
                "detail": "base pass -> candidate fail",
            })
        elif base == "pass" and cand == "pass":
            preserved.append(sample_id)
        elif kind == "original_failure" and base == "fail" and cand == "pass":
            fixed.append(sample_id)
        elif kind == "original_failure" and base == "fail" and cand == "fail":
            not_fixed.append(sample_id)
            violations.append({
                "code": "original_failure_not_fixed",
                "sample": sample_id,
                "detail": "candidate still fails the original failure sample",
            })
    if not fixed:
        violations.append({
            "code": "no_original_failure_fixed",
            "sample": None,
            "detail": "candidate did not fix any original failure sample",
        })
    if review["result"] != "pass":
        violations.append({
            "code": "review_not_passed",
            "sample": None,
            "detail": f"review result is {review['result']}",
        })

    old_effective = skill["effective_version"]
    record_id = f"eval-{len(state['evaluations']) + 1}"
    record = {
        "id": record_id,
        "skill": skill_name,
        "base_version": old_effective,
        "candidate_version": candidate["version"],
        "candidate_fingerprint": candidate["fingerprint"],
        "samples_version": samples_version,
        "sample_count": len(samples),
        "fixed_samples": fixed,
        "preserved_samples": preserved,
        "not_fixed": not_fixed,
        "unobserved": unobserved,
        "regressions": regressions,
        "review": review,
        "result": "approved" if not violations else "blocked",
        "violations": violations,
        "effective_version_after": old_effective,
    }
    if not violations:
        if old_effective in skill["versions"]:
            skill["versions"][old_effective]["status"] = "superseded"
        skill["version_sequence"] += 1
        sequence = skill["version_sequence"]
        skill["versions"][candidate["version"]] = {
            "version": candidate["version"],
            "fingerprint": candidate["fingerprint"],
            "status": "verified",
            "sequence": sequence,
            "sample_version": samples_version,
            "evaluation_id": record_id,
        }
        skill["effective_version"] = candidate["version"]
        skill["verified_version"] = candidate["version"]
        skill["status"] = "active"
        record["effective_version_after"] = candidate["version"]
    state["evaluations"].append(record)
    result = {
        "ok": not violations,
        "command": "evaluate",
        "exit_code": 0 if not violations else 1,
        "verdict": "approved" if not violations else "blocked",
        "skill": skill_name,
        "previous_effective_version": old_effective,
        "effective_version": skill["effective_version"],
        "candidate_version": candidate["version"],
        "evaluation_id": record_id,
        "fixed_samples": fixed,
        "regressions": regressions,
        "violations": violations,
        "evaluation": record,
    }
    return (0 if not violations else 1), result


def _results(value, path: str) -> dict:
    if not isinstance(value, dict):
        raise InputError("invalid_type", f"{path} must be an object")
    results = {}
    for key, outcome in value.items():
        if not isinstance(key, str) or not key.strip():
            raise InputError("invalid_value", f"{path} keys must be non-empty sample ids")
        results[key] = _enum(outcome, OUTCOMES, f"{path}.{key}")
    return results


def handle_compare(payload) -> tuple[int, dict]:
    _expect_keys(
        payload,
        "input",
        ("skill", "samples_version", "conditions", "isolated", "base", "candidate", "samples", "review"),
    )
    skill_name = _name(payload["skill"], "skill")
    samples_version = _string(payload["samples_version"], "samples_version")
    conditions = _conditions(payload["conditions"], "conditions")
    isolated = _boolean(payload["isolated"], "isolated")
    _expect_keys(payload["base"], "base", ("version", "conditions", "results"))
    base_version = _version(payload["base"]["version"], "base.version")
    base_conditions = _conditions(payload["base"]["conditions"], "base.conditions")
    base_results = _results(payload["base"]["results"], "base.results")
    _expect_keys(payload["candidate"], "candidate", ("version", "conditions", "results"))
    candidate_version = _version(payload["candidate"]["version"], "candidate.version")
    candidate_conditions = _conditions(payload["candidate"]["conditions"], "candidate.conditions")
    candidate_results = _results(payload["candidate"]["results"], "candidate.results")
    raw_samples = _list(payload["samples"], "samples")
    if not raw_samples:
        raise InputError("invalid_value", "samples must not be empty")
    samples = []
    seen = set()
    for index, raw in enumerate(raw_samples):
        path = f"samples[{index}]"
        _expect_keys(raw, path, ("id", "kind"))
        sample_id = _string(raw["id"], f"{path}.id")
        if sample_id in seen:
            raise InputError("duplicate_sample", f"{path}.id: duplicate sample id {sample_id}")
        seen.add(sample_id)
        samples.append({"id": sample_id, "kind": _enum(raw["kind"], SAMPLE_KINDS, f"{path}.kind")})
    review = _review(payload["review"], "review")

    violations = []
    for side, side_conditions in (("base", base_conditions), ("candidate", candidate_conditions)):
        changed = sorted(key for key in conditions if side_conditions[key] != conditions[key])
        if changed:
            violations.append({
                "code": "standard_changed",
                "side": side,
                "keys": changed,
                "detail": f"{side} conditions differ from the fixed conditions",
            })

    declared = [sample["id"] for sample in samples]
    declared_set = set(declared)
    base_ids = set(base_results)
    candidate_ids = set(candidate_results)
    for sample_id in sorted(base_ids - declared_set):
        if base_results[sample_id] == "fail":
            violations.append({
                "code": "omitted_failed_sample",
                "sample": sample_id,
                "side": "base",
                "detail": "a failing base sample is absent from the declared sample list",
            })
        else:
            violations.append({
                "code": "undeclared_sample",
                "sample": sample_id,
                "side": "base",
                "detail": "base result is not declared in samples",
            })
    for sample_id in sorted(candidate_ids - declared_set):
        violations.append({
            "code": "undeclared_sample",
            "sample": sample_id,
            "side": "candidate",
            "detail": "candidate result is not declared in samples",
        })
    for sample_id in declared:
        if sample_id not in base_ids:
            violations.append({
                "code": "missing_sample",
                "sample": sample_id,
                "side": "base",
                "detail": "declared sample is missing from base results",
            })
        if sample_id not in candidate_ids:
            violations.append({
                "code": "missing_sample",
                "sample": sample_id,
                "side": "candidate",
                "detail": "declared sample is missing from candidate results",
            })

    base_failed = [
        sample["id"]
        for sample in samples
        if sample["kind"] == "original_failure" and base_results.get(sample["id"]) == "fail"
    ]
    if not base_failed:
        violations.append({
            "code": "base_not_reproduced",
            "sample": None,
            "detail": "base version does not reproduce any original failure",
        })
    if conditions["irreversible"] and not isolated:
        violations.append({
            "code": "isolation_required",
            "sample": None,
            "detail": "irreversible tasks require isolated samples",
        })

    fixed = []
    preserved = []
    for sample in samples:
        sample_id = sample["id"]
        if sample_id not in base_results or sample_id not in candidate_results:
            continue
        base = base_results[sample_id]
        cand = candidate_results[sample_id]
        if base == "unknown" or cand == "unknown":
            violations.append({
                "code": "unobserved_sample",
                "sample": sample_id,
                "detail": f"base {base} -> candidate {cand}",
            })
            continue
        kind = sample["kind"]
        if base == "pass" and cand == "fail":
            if kind == "neighbor":
                code = "neighbor_misused"
            elif kind == "existing":
                code = "existing_regression"
            else:
                code = "regression"
            violations.append({
                "code": code,
                "sample": sample_id,
                "detail": "base pass -> candidate fail",
            })
        elif base == "pass" and cand == "pass":
            preserved.append(sample_id)
        elif kind == "original_failure" and base == "fail" and cand == "pass":
            fixed.append(sample_id)
        elif kind == "original_failure" and base == "fail" and cand == "fail":
            violations.append({
                "code": "original_failure_not_fixed",
                "sample": sample_id,
                "detail": "candidate still fails the original failure sample",
            })
    if review["result"] != "pass":
        violations.append({
            "code": "review_not_passed",
            "sample": None,
            "detail": f"review result is {review['result']}",
        })

    verdict = "improved" if not violations else "blocked"
    result = {
        "ok": not violations,
        "command": "compare",
        "exit_code": 0 if not violations else 1,
        "verdict": verdict,
        "skill": skill_name,
        "samples_version": samples_version,
        "base_version": base_version,
        "candidate_version": candidate_version,
        "conditions_fingerprint": canonical_sha256(conditions),
        "base_failed": base_failed,
        "fixed": fixed,
        "preserved": preserved,
        "review": review,
        "violations": violations,
    }
    return (0 if not violations else 1), result


def _field_verification(value, path: str) -> dict:
    _expect_keys(value, path, ("mode",), ("observations", "observed_real_task", "result", "note"))
    normalized = {"mode": _enum(value["mode"], FIELD_MODES, f"{path}.mode")}
    if "observed_real_task" in value:
        normalized["observed_real_task"] = _boolean(value["observed_real_task"], f"{path}.observed_real_task")
    if "result" in value:
        normalized["result"] = _string(value["result"], f"{path}.result", allow_empty=True)
    if "note" in value:
        normalized["note"] = _string(value["note"], f"{path}.note", allow_empty=True)
    if "observations" in value:
        raw_observations = _list(value["observations"], f"{path}.observations")
        observations = []
        for index, raw in enumerate(raw_observations):
            item_path = f"{path}.observations[{index}]"
            _expect_keys(
                raw,
                item_path,
                (
                    "device",
                    "client",
                    "new_session",
                    "no_original_context",
                    "real_task",
                    "different_device",
                    "loaded_fingerprint",
                    "task_result",
                ),
                ("note",),
            )
            item = {
                "device": _string(raw["device"], f"{item_path}.device"),
                "client": _string(raw["client"], f"{item_path}.client"),
                "new_session": _boolean(raw["new_session"], f"{item_path}.new_session"),
                "no_original_context": _boolean(raw["no_original_context"], f"{item_path}.no_original_context"),
                "real_task": _boolean(raw["real_task"], f"{item_path}.real_task"),
                "different_device": _boolean(raw["different_device"], f"{item_path}.different_device"),
                "loaded_fingerprint": _string(raw["loaded_fingerprint"], f"{item_path}.loaded_fingerprint"),
                "task_result": _string(raw["task_result"], f"{item_path}.task_result"),
            }
            if "note" in raw:
                item["note"] = _string(raw["note"], f"{item_path}.note", allow_empty=True)
            observations.append(item)
        normalized["observations"] = observations
    return normalized


def _evaluate_field_verification(field_verification: dict | None, fingerprint: str) -> tuple[str, bool, str, list, list]:
    if field_verification is None:
        return "pending_field_verify", False, "field_verification_missing", ["field_verification"], []
    if field_verification["mode"] == "offline_replay":
        ignored = []
        if field_verification.get("observed_real_task") is True:
            ignored.append("observed_real_task")
        if "result" in field_verification and field_verification["result"] not in {"", "pending_field_verify"}:
            ignored.append("result")
        return "pending_field_verify", False, "offline_replay_only", ["real_field_observation"], ignored
    unmet = []
    observations = field_verification.get("observations", [])
    if not observations:
        unmet.append("observations")
    for index, observation in enumerate(observations):
        prefix = f"observations[{index}]"
        if not observation["new_session"]:
            unmet.append(f"{prefix}.new_session")
        if not observation["no_original_context"]:
            unmet.append(f"{prefix}.no_original_context")
        if not observation["real_task"]:
            unmet.append(f"{prefix}.real_task")
        if not observation["different_device"]:
            unmet.append(f"{prefix}.different_device")
        if observation["loaded_fingerprint"] != fingerprint:
            unmet.append(f"{prefix}.loaded_fingerprint")
        if observation["task_result"] != "pass":
            unmet.append(f"{prefix}.task_result")
    if unmet:
        return "pending_field_verify", False, "field_observations_incomplete", unmet, []
    return "verified", True, "field_observations_complete", [], []


def handle_distribute(state: dict, payload) -> tuple[int, dict]:
    _expect_keys(
        payload,
        "input",
        ("skill", "version", "fingerprint", "targets"),
        ("field_verification", "date"),
    )
    skill_name = _name(payload["skill"], "skill")
    version = _version(payload["version"], "version")
    fingerprint = _fingerprint(payload["fingerprint"], "fingerprint")
    raw_targets = _list(payload["targets"], "targets")
    if not raw_targets:
        raise InputError("invalid_value", "targets must not be empty")
    targets = []
    for index, raw in enumerate(raw_targets):
        path = f"targets[{index}]"
        _expect_keys(raw, path, ("device", "client", "authorized"))
        targets.append({
            "device": _string(raw["device"], f"{path}.device"),
            "client": _string(raw["client"], f"{path}.client"),
            "authorized": _boolean(raw["authorized"], f"{path}.authorized"),
        })
    date_text = None
    if "date" in payload:
        date_text, _ = _date(payload["date"], "date")
    field_verification = None
    if "field_verification" in payload:
        field_verification = _field_verification(payload["field_verification"], "field_verification")

    if any(not target["authorized"] for target in targets):
        raise BlockedError("unauthorized_target", "every distribution target must be authorized")
    if skill_name not in state["skills"]:
        raise BlockedError("unknown_skill", f"unknown skill: {skill_name}")
    skill = state["skills"][skill_name]
    if skill["status"] != "active":
        raise BlockedError("skill_not_active", f"skill is {skill['status']}: {skill_name}")
    if version != skill["effective_version"]:
        raise BlockedError("version_not_effective", f"version {version} is not the effective version")
    recorded = skill["versions"].get(version)
    if recorded is None or recorded.get("fingerprint") != fingerprint:
        raise BlockedError("fingerprint_mismatch", "version fingerprint does not match the recorded version")

    field_status, closed, reason, unmet, ignored_claims = _evaluate_field_verification(field_verification, fingerprint)
    entry = {
        "id": f"dist-{len(state['distributions']) + 1}",
        "skill": skill_name,
        "version": version,
        "fingerprint": fingerprint,
        "targets": targets,
        "field_status": field_status,
        "closed": closed,
        "reason": reason,
        "unmet": unmet,
        "ignored_claims": ignored_claims,
    }
    if date_text is not None:
        entry["date"] = date_text
    state["distributions"].append(entry)
    result = {
        "ok": True,
        "command": "distribute",
        "exit_code": 0,
        "distribution_id": entry["id"],
        "skill": skill_name,
        "version": version,
        "fingerprint": fingerprint,
        "targets": targets,
        "field_status": field_status,
        "closed": closed,
        "reason": reason,
        "unmet": unmet,
        "ignored_claims": ignored_claims,
    }
    if date_text is not None:
        result["date"] = date_text
    return 0, result


def handle_regress(state: dict, payload) -> tuple[int, dict]:
    _expect_keys(
        payload,
        "input",
        ("skill", "problem_version", "sample_id", "evidence"),
        ("date", "reverify", "source"),
    )
    skill_name = _name(payload["skill"], "skill")
    problem_version = _version(payload["problem_version"], "problem_version")
    sample_id = _string(payload["sample_id"], "sample_id")
    evidence = _string(payload["evidence"], "evidence")
    date_text = None
    if "date" in payload:
        date_text, _ = _date(payload["date"], "date")
    source = _enum(payload.get("source", "regression"), REGRESS_SOURCES, "source")
    reverify = None
    if "reverify" in payload:
        _expect_keys(payload["reverify"], "reverify", ("result", "keep_change"), ("note",))
        reverify = {
            "result": _enum(payload["reverify"]["result"], REVIEW_RESULTS, "reverify.result"),
            "keep_change": _boolean(payload["reverify"]["keep_change"], "reverify.keep_change"),
        }
        if "note" in payload["reverify"]:
            reverify["note"] = _string(payload["reverify"]["note"], "reverify.note", allow_empty=True)

    if skill_name not in state["skills"]:
        raise BlockedError("unknown_skill", f"unknown skill: {skill_name}")
    skill = state["skills"][skill_name]
    if skill["status"] in {"retired", "merged"}:
        raise BlockedError("skill_not_active", f"skill is {skill['status']}: {skill_name}")
    if problem_version not in skill["versions"]:
        raise BlockedError("unknown_version", f"unknown version: {problem_version}")

    old_effective = skill["effective_version"]
    versions = skill["versions"]
    versions[problem_version]["status"] = "paused"
    restored_version = None
    if old_effective == problem_version:
        candidates = [
            (entry["sequence"], name)
            for name, entry in versions.items()
            if name != problem_version and entry["status"] in {"verified", "superseded"}
        ]
        if candidates:
            restored_version = max(candidates)[1]
            versions[restored_version]["status"] = "verified"
            skill["effective_version"] = restored_version
            skill["verified_version"] = restored_version
            skill["status"] = "active"
        else:
            skill["effective_version"] = None
            skill["verified_version"] = None
            skill["status"] = "paused"
    elif skill["verified_version"] == problem_version:
        candidates = [
            (entry["sequence"], name)
            for name, entry in versions.items()
            if name != problem_version and entry["status"] in {"verified", "superseded"}
        ]
        if candidates:
            restored_version = max(candidates)[1]
            versions[restored_version]["status"] = "verified"
            skill["effective_version"] = restored_version
            skill["verified_version"] = restored_version
            skill["status"] = "active"
        else:
            skill["effective_version"] = None
            skill["verified_version"] = None
            skill["status"] = "paused"
    else:
        restored_version = old_effective
        if restored_version is not None and restored_version in versions:
            versions[restored_version]["status"] = "verified"
            skill["verified_version"] = restored_version
            skill["status"] = "active"

    recurrence_id = f"rec-{len(state['recurrences']) + 1}"
    existing_issue = next(
        (
            issue
            for issue in state["issues"]
            if issue.get("skill") == skill_name and issue.get("sample_id") == sample_id
        ),
        None,
    )
    if existing_issue is None:
        issue_id = f"issue-{len(state['issues']) + 1}"
        issue = {
            "id": issue_id,
            "skill": skill_name,
            "sample_id": sample_id,
            "status": "open",
            "recurrences": [recurrence_id],
            "reopened_count": 0,
        }
        if date_text is not None:
            issue["opened_date"] = date_text
        state["issues"].append(issue)
        reopened = False
    else:
        issue = existing_issue
        issue_id = issue["id"]
        issue["status"] = "open"
        issue["recurrences"].append(recurrence_id)
        issue["reopened_count"] = issue.get("reopened_count", 0) + 1
        if date_text is not None:
            issue["reopened_date"] = date_text
        reopened = True

    if reverify is not None:
        if reverify["result"] == "pass":
            issue["status"] = "closed"
            if date_text is not None:
                issue["closed_date"] = date_text
        if reverify["keep_change"] is False:
            versions[problem_version]["status"] = "retired"

    record = {
        "id": recurrence_id,
        "skill": skill_name,
        "problem_version": problem_version,
        "sample_id": sample_id,
        "evidence": evidence,
        "source": source,
        "date": date_text,
        "issue_id": issue_id,
        "reopened": reopened,
        "paused_version": problem_version,
        "restored_version": restored_version,
        "reverify": reverify,
        "effective_version_after": skill["effective_version"],
        "skill_status_after": skill["status"],
    }
    state["recurrences"].append(record)
    result = {
        "ok": True,
        "command": "regress",
        "exit_code": 0,
        "recurrence_id": recurrence_id,
        "issue_id": issue_id,
        "reopened": reopened,
        "paused_version": problem_version,
        "restored_version": restored_version,
        "effective_version": skill["effective_version"],
        "skill_status": skill["status"],
        "reverify": reverify,
        "recurrence": record,
    }
    return 0, result


def _skill_record(payload: dict) -> dict:
    name = _name(payload["name"], "name")
    owner = _string(payload["owner"], "owner")
    _expect_keys(payload["trigger_boundary"], "trigger_boundary", ("trigger", "do_not_trigger"))
    trigger_boundary = {
        "trigger": _string(payload["trigger_boundary"]["trigger"], "trigger_boundary.trigger"),
        "do_not_trigger": _string(
            payload["trigger_boundary"]["do_not_trigger"], "trigger_boundary.do_not_trigger"
        ),
    }
    positive_examples = _string_list(payload["positive_examples"], "positive_examples")
    negative_examples = _string_list(payload["negative_examples"], "negative_examples")
    review_cycle_days = _integer(payload["review_cycle_days"], "review_cycle_days", minimum=1)
    invalidation_conditions = _string_list(payload["invalidation_conditions"], "invalidation_conditions")
    executable_validation = _string(payload["executable_validation"], "executable_validation")
    _expect_keys(payload["initial_version"], "initial_version", ("version", "fingerprint"))
    version = _version(payload["initial_version"]["version"], "initial_version.version")
    fingerprint = _fingerprint(payload["initial_version"]["fingerprint"], "initial_version.fingerprint")
    return {
        "name": name,
        "owner": owner,
        "status": "active",
        "effective_version": version,
        "verified_version": version,
        "trigger_boundary": trigger_boundary,
        "positive_examples": positive_examples,
        "negative_examples": negative_examples,
        "review_cycle_days": review_cycle_days,
        "last_reviewed": None,
        "next_review_due": None,
        "invalidation_conditions": invalidation_conditions,
        "executable_validation": executable_validation,
        "versions": {
            version: {
                "version": version,
                "fingerprint": fingerprint,
                "status": "verified",
                "sequence": 1,
                "sample_version": None,
            }
        },
        "version_sequence": 1,
        "usage": None,
        "overlap_with": [],
        "merge_target": None,
        "retired_reason": None,
    }


def _apply_update_fields(skill: dict, payload: dict) -> None:
    if "owner" in payload:
        skill["owner"] = _string(payload["owner"], "owner")
    if "trigger_boundary" in payload:
        _expect_keys(payload["trigger_boundary"], "trigger_boundary", ("trigger", "do_not_trigger"))
        skill["trigger_boundary"] = {
            "trigger": _string(payload["trigger_boundary"]["trigger"], "trigger_boundary.trigger"),
            "do_not_trigger": _string(
                payload["trigger_boundary"]["do_not_trigger"], "trigger_boundary.do_not_trigger"
            ),
        }
    if "positive_examples" in payload:
        skill["positive_examples"] = _string_list(payload["positive_examples"], "positive_examples")
    if "negative_examples" in payload:
        skill["negative_examples"] = _string_list(payload["negative_examples"], "negative_examples")
    if "review_cycle_days" in payload:
        skill["review_cycle_days"] = _integer(payload["review_cycle_days"], "review_cycle_days", minimum=1)
    if "invalidation_conditions" in payload:
        skill["invalidation_conditions"] = _string_list(
            payload["invalidation_conditions"], "invalidation_conditions"
        )
    if "executable_validation" in payload:
        skill["executable_validation"] = _string(payload["executable_validation"], "executable_validation")


def _record_review_fields(skill: dict, date_text: str, parsed_date: date, usage: dict, overlap_with: list[str]) -> None:
    skill["usage"] = usage
    skill["overlap_with"] = overlap_with
    skill["last_reviewed"] = date_text
    skill["next_review_due"] = (parsed_date + timedelta(days=skill["review_cycle_days"])).isoformat()


def _validate_merge_target(state: dict, skill_name: str, duplicate_of: str) -> None:
    if duplicate_of == skill_name:
        raise BlockedError("merge_target_invalid", "merge target must be a different skill")
    target = state["skills"].get(duplicate_of)
    if target is None or target["status"] != "active":
        raise BlockedError("merge_target_invalid", f"merge target is missing or inactive: {duplicate_of}")


def handle_lifecycle(state: dict, payload) -> tuple[int, dict]:
    if not isinstance(payload, dict):
        raise InputError("invalid_type", "input must be an object")
    action = _string(payload.get("action"), "action")
    if action not in {"register", "update", "review"}:
        raise InputError("invalid_value", "action must be one of: register, update, review")

    if action == "register":
        _expect_keys(
            payload,
            "input",
            (
                "action",
                "name",
                "owner",
                "trigger_boundary",
                "positive_examples",
                "negative_examples",
                "review_cycle_days",
                "invalidation_conditions",
                "executable_validation",
                "initial_version",
            ),
        )
        skill = _skill_record(payload)
        if skill["name"] in state["skills"]:
            raise BlockedError("duplicate_skill", f"skill already exists: {skill['name']}")
        state["skills"][skill["name"]] = skill
        return 0, {
            "ok": True,
            "command": "lifecycle",
            "action": "register",
            "exit_code": 0,
            "skill": skill,
        }

    if action == "update":
        _expect_keys(
            payload,
            "input",
            ("action", "skill"),
            (
                "owner",
                "trigger_boundary",
                "positive_examples",
                "negative_examples",
                "review_cycle_days",
                "invalidation_conditions",
                "executable_validation",
            ),
        )
        skill_name = _name(payload["skill"], "skill")
        update_keys = set(payload) - {"action", "skill"}
        if not update_keys:
            raise InputError("no_updates", "update requires at least one lifecycle field")
        if skill_name not in state["skills"]:
            raise BlockedError("unknown_skill", f"unknown skill: {skill_name}")
        skill = state["skills"][skill_name]
        if skill["status"] in {"retired", "merged"}:
            raise BlockedError("skill_not_active", f"skill is {skill['status']}: {skill_name}")
        _apply_update_fields(skill, payload)
        return 0, {
            "ok": True,
            "command": "lifecycle",
            "action": "update",
            "exit_code": 0,
            "skill": skill,
        }

    _expect_keys(
        payload,
        "input",
        ("action", "skill", "date", "usage", "overlap_with", "proposed"),
        ("duplicate_of", "reason_kind", "evidence"),
    )
    skill_name = _name(payload["skill"], "skill")
    date_text, parsed_date = _date(payload["date"], "date")
    _expect_keys(payload["usage"], "usage", ("calls", "window_days"), ("low_usage_max_calls",))
    calls = _integer(payload["usage"]["calls"], "usage.calls", minimum=0)
    window_days = _integer(payload["usage"]["window_days"], "usage.window_days", minimum=1)
    threshold = 1
    if "low_usage_max_calls" in payload["usage"]:
        threshold = _integer(payload["usage"]["low_usage_max_calls"], "usage.low_usage_max_calls", minimum=1)
    overlap_with = _list(payload["overlap_with"], "overlap_with")
    normalized_overlap = []
    for index, item in enumerate(overlap_with):
        name = _name(item, f"overlap_with[{index}]")
        if name == skill_name:
            raise InputError("invalid_overlap", "overlap_with must not include the skill itself")
        normalized_overlap.append(name)
    proposed = _enum(payload["proposed"], PROPOSALS, "proposed")
    duplicate_of = None
    if "duplicate_of" in payload:
        duplicate_of = _string(payload["duplicate_of"], "duplicate_of")
    reason_kind = None
    if "reason_kind" in payload:
        reason_kind = _enum(payload["reason_kind"], RETIRE_REASONS, "reason_kind")
    evidence = None
    if "evidence" in payload:
        evidence = _string(payload["evidence"], "evidence", allow_empty=True)

    if skill_name not in state["skills"]:
        raise BlockedError("unknown_skill", f"unknown skill: {skill_name}")
    skill = state["skills"][skill_name]
    if skill["status"] in {"retired", "merged"}:
        raise BlockedError("skill_not_active", f"skill is {skill['status']}: {skill_name}")
    for name in normalized_overlap:
        if name not in state["skills"]:
            raise InputError("invalid_overlap", f"overlap_with references an unknown skill: {name}")
    usage = {"calls": calls, "window_days": window_days}
    low_usage = calls < threshold

    if proposed == "keep":
        _record_review_fields(skill, date_text, parsed_date, usage, normalized_overlap)
        decision = {
            "id": f"dec-{len(state['decisions']) + 1}",
            "action": "review",
            "skill": skill_name,
            "proposed": "keep",
            "date": date_text,
            "next_review_due": skill["next_review_due"],
            "low_usage": low_usage,
            "overlap_with": normalized_overlap,
            "reason": "low_usage_review_only" if low_usage else "reviewed",
        }
        state["decisions"].append(decision)
        return 0, {
            "ok": True,
            "command": "lifecycle",
            "action": "review",
            "exit_code": 0,
            "low_usage": low_usage,
            "next_review_due": skill["next_review_due"],
            "decision": decision,
            "skill": skill,
        }

    if proposed == "merge":
        if not duplicate_of or not evidence:
            if low_usage:
                raise BlockedError("low_usage_alone_insufficient", "low usage alone cannot merge a skill")
            raise BlockedError("insufficient_evidence", "merge requires duplicate_of and evidence")
        _validate_merge_target(state, skill_name, duplicate_of)
        _record_review_fields(skill, date_text, parsed_date, usage, normalized_overlap)
        skill["status"] = "merged"
        skill["merge_target"] = duplicate_of
        skill["retired_reason"] = {"kind": "duplicate", "target": duplicate_of, "evidence": evidence}
        for entry in skill["versions"].values():
            if entry["status"] in {"verified", "superseded", "paused"}:
                entry["status"] = "merged"
        skill["effective_version"] = None
        skill["verified_version"] = None
        decision = {
            "id": f"dec-{len(state['decisions']) + 1}",
            "action": "merge",
            "skill": skill_name,
            "target": duplicate_of,
            "reason_kind": "duplicate",
            "evidence": evidence,
            "date": date_text,
            "next_review_due": skill["next_review_due"],
            "low_usage": low_usage,
            "overlap_with": normalized_overlap,
        }
        state["decisions"].append(decision)
        return 0, {
            "ok": True,
            "command": "lifecycle",
            "action": "merge",
            "exit_code": 0,
            "low_usage": low_usage,
            "decision": decision,
            "skill": skill,
        }

    if not reason_kind or not evidence:
        if low_usage:
            raise BlockedError("low_usage_alone_insufficient", "low usage alone cannot retire a skill")
        raise BlockedError("insufficient_evidence", "retire requires a reason_kind and evidence")
    if reason_kind == "duplicate":
        if not duplicate_of:
            if low_usage:
                raise BlockedError("low_usage_alone_insufficient", "low usage alone cannot retire a skill")
            raise BlockedError("insufficient_evidence", "duplicate retirement requires duplicate_of")
        _validate_merge_target(state, skill_name, duplicate_of)
    _record_review_fields(skill, date_text, parsed_date, usage, normalized_overlap)
    skill["status"] = "retired"
    retired_reason = {"kind": reason_kind, "evidence": evidence}
    if duplicate_of is not None:
        retired_reason["duplicate_of"] = duplicate_of
    skill["retired_reason"] = retired_reason
    for entry in skill["versions"].values():
        if entry["status"] in {"verified", "superseded", "paused"}:
            entry["status"] = "retired"
    skill["effective_version"] = None
    skill["verified_version"] = None
    decision = {
        "id": f"dec-{len(state['decisions']) + 1}",
        "action": "retire",
        "skill": skill_name,
        "reason_kind": reason_kind,
        "evidence": evidence,
        "date": date_text,
        "next_review_due": skill["next_review_due"],
        "low_usage": low_usage,
        "overlap_with": normalized_overlap,
    }
    if duplicate_of is not None:
        decision["duplicate_of"] = duplicate_of
    state["decisions"].append(decision)
    return 0, {
        "ok": True,
        "command": "lifecycle",
        "action": "retire",
        "exit_code": 0,
        "low_usage": low_usage,
        "decision": decision,
        "skill": skill,
    }


def _lifecycle_complete(skill: dict) -> bool:
    boundary = skill.get("trigger_boundary")
    return bool(
        isinstance(skill.get("owner"), str)
        and skill["owner"].strip()
        and isinstance(boundary, dict)
        and boundary.get("trigger")
        and boundary.get("do_not_trigger")
        and skill.get("positive_examples")
        and skill.get("negative_examples")
        and type(skill.get("review_cycle_days")) is int
        and skill["review_cycle_days"] >= 1
        and skill.get("invalidation_conditions")
        and isinstance(skill.get("executable_validation"), str)
        and skill["executable_validation"].strip()
    )


def build_status(state: dict, skill_filter: str | None = None) -> dict:
    if skill_filter is not None:
        skill_filter = _name(skill_filter, "skill")
        if skill_filter not in state["skills"]:
            raise InputError("unknown_skill", f"unknown skill: {skill_filter}")
    names = sorted(state["skills"]) if skill_filter is None else [skill_filter]
    summaries = []
    status_counts = {status: 0 for status in sorted(SKILL_STATUSES)}
    for name in names:
        skill = state["skills"][name]
        status_counts[skill["status"]] = status_counts.get(skill["status"], 0) + 1
        open_issues = sum(
            1 for issue in state["issues"] if issue.get("skill") == name and issue.get("status") == "open"
        )
        distributions = [entry for entry in state["distributions"] if entry.get("skill") == name]
        last_distribution = None
        if distributions:
            latest = distributions[-1]
            last_distribution = {
                "id": latest["id"],
                "version": latest["version"],
                "field_status": latest["field_status"],
                "closed": latest["closed"],
            }
        summaries.append({
            "name": name,
            "status": skill["status"],
            "owner": skill["owner"],
            "effective_version": skill["effective_version"],
            "verified_version": skill["verified_version"],
            "review_cycle_days": skill["review_cycle_days"],
            "last_reviewed": skill["last_reviewed"],
            "next_review_due": skill["next_review_due"],
            "open_issues": open_issues,
            "overlap_with": skill["overlap_with"],
            "merge_target": skill["merge_target"],
            "lifecycle_complete": _lifecycle_complete(skill),
            "version_count": len(skill["versions"]),
            "last_distribution": last_distribution,
        })
    pending_field_verify = sum(
        1 for entry in state["distributions"] if not entry.get("closed", False)
    )
    open_issues_total = sum(1 for issue in state["issues"] if issue.get("status") == "open")
    return {
        "ok": True,
        "command": "status",
        "exit_code": 0,
        "schema": SCHEMA,
        "skill_count": len(summaries),
        "status_counts": status_counts,
        "pending_field_verify": pending_field_verify,
        "open_issues": open_issues_total,
        "skills": summaries,
    }


def render_human(payload: dict) -> str:
    lines = []
    for key in ("command", "action", "ok", "verdict", "code", "message", "effective_version", "field_status", "closed"):
        if key in payload:
            value = payload[key]
            if isinstance(value, bool):
                value = "true" if value else "false"
            lines.append(f"{key}: {value}")
    violations = payload.get("violations") or []
    if violations:
        rendered = []
        for item in violations:
            code = item.get("code", "violation")
            sample = item.get("sample")
            rendered.append(f"{code}:{sample}" if sample else code)
        lines.append("violations: " + ", ".join(rendered))
    regressions = payload.get("regressions") or []
    if regressions:
        lines.append("regressions: " + ", ".join(
            f"{item['sample']}:{item['reason']}" for item in regressions
        ))
    if not lines:
        lines.append(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return "\n".join(lines)


def emit(payload: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2))
    else:
        print(render_human(payload))


def build_parser() -> argparse.ArgumentParser:
    parser = LifecycleParser(
        prog="skills_lifecycle.py",
        description="Offline skill lifecycle governance kernel (ADMIT-03, LOOP-02..04).",
    )
    subparsers = parser.add_subparsers(dest="command", parser_class=LifecycleParser)
    for command in ("evaluate", "distribute", "regress", "lifecycle"):
        sub = subparsers.add_parser(command)
        sub.add_argument("--state", required=True, help="Path to the JSON lifecycle state file")
        sub.add_argument("--input", required=True, help="Path to a JSON input file, or - for stdin")
        sub.add_argument("--json", action="store_true", help="Print structured JSON output")
    compare = subparsers.add_parser("compare")
    compare.add_argument("--input", required=True, help="Path to a JSON input file, or - for stdin")
    compare.add_argument("--json", action="store_true", help="Print structured JSON output")
    status = subparsers.add_parser("status")
    status.add_argument("--state", required=True, help="Path to the JSON lifecycle state file")
    status.add_argument("--skill", default=None, help="Limit the summary to one skill")
    status.add_argument("--json", action="store_true", help="Print structured JSON output")
    return parser


def run_command(args) -> int:
    if args.command == "status":
        state = load_state(args.state, allow_missing=False)
        result = build_status(state, args.skill)
        emit(result, args.json)
        return 0
    if args.command == "compare":
        payload = load_input(args.input)
        assert_no_sensitive(payload)
        exit_code, result = handle_compare(payload)
        emit(result, args.json)
        return exit_code

    payload = load_input(args.input)
    assert_no_sensitive(payload)
    allow_missing = args.command == "lifecycle" and isinstance(payload, dict) and payload.get("action") == "register"
    state = load_state(args.state, allow_missing=allow_missing)
    if args.command == "evaluate":
        exit_code, result = handle_evaluate(state, payload)
        save_state(args.state, state)
        emit(result, args.json)
        return exit_code
    if args.command == "distribute":
        exit_code, result = handle_distribute(state, payload)
        save_state(args.state, state)
        emit(result, args.json)
        return exit_code
    if args.command == "regress":
        exit_code, result = handle_regress(state, payload)
        save_state(args.state, state)
        emit(result, args.json)
        return exit_code
    if args.command == "lifecycle":
        exit_code, result = handle_lifecycle(state, payload)
        save_state(args.state, state)
        emit(result, args.json)
        return exit_code
    raise InputError("usage", f"unknown command: {args.command}")


def main(argv=None) -> int:
    configure_utf8_output()
    parser = build_parser()
    args = None
    try:
        args = parser.parse_args(argv)
        if not getattr(args, "command", None):
            raise InputError("usage", "a subcommand is required")
        return run_command(args)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        if getattr(args, "json", False):
            error_payload = {
                "ok": False,
                "command": getattr(args, "command", None),
                "exit_code": 2,
                "error": {"code": exc.code, "message": str(exc)},
            }
            print(json.dumps(error_payload, ensure_ascii=False, sort_keys=True, indent=2))
        return 2
    except BlockedError as exc:
        emit(exc.payload(getattr(args, "command", None)), getattr(args, "json", False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
