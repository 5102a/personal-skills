#!/usr/bin/env python3
"""Offline cross-device skill trace merge, timeline and metric recomputation."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import sys
from urllib.parse import unquote
import unicodedata

SCHEMA = 1
PENDING_REASONS = ("low_frequency", "not_rechecked", "insufficient_window", "deferred")
CATEGORY_KEYS = (
    "correct_use",
    "missed_selection",
    "not_installed",
    "load_failure",
    "wrong_selection_not_executed",
    "misuse",
    "not_applicable_unused",
    "unobservable",
    "unknown_applicability",
)
ALIAS_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
SKILL_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
VERSION_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
EVENT_REQUIRED = (
    "event_id",
    "device",
    "client",
    "agent",
    "role",
    "project",
    "task",
    "attempt",
    "skill",
    "skill_version",
    "time",
    "trigger",
    "auto_eligible",
    "manual_only",
    "applicability",
    "applicability_criteria",
    "discovery",
    "load",
    "execution",
    "observability",
    "failure_stage",
    "rework_rounds",
    "interventions",
    "elapsed_ms",
    "tokens",
    "acceptance",
    "actions",
    "artifacts",
)
EVENT_OPTIONAL = (
    "record_type",
    "schema",
    "parent_event",
    "parent_task",
    "skill_source",
    "unobservable_reason",
    "scope_changed",
    "candidates",
    "selection_reason",
)
EVENT_ALLOWED = set(EVENT_REQUIRED) | set(EVENT_OPTIONAL)
ENTRY_ALLOWED = {
    "record_type",
    "schema",
    "entry_id",
    "device",
    "client",
    "role",
    "skill",
    "target_version",
    "runtime_version",
    "status",
    "time",
    "reason",
}
IMPROVEMENT_ALLOWED = {
    "record_type",
    "schema",
    "improvement_id",
    "skill",
    "version",
    "status",
    "pending_reason",
    "recurrence_count",
    "observation_hours",
    "time",
}
FILTER_KEYS = ("skill", "device", "client", "role", "project", "version", "task")
RECEIPT_REQUIRED = (
    "receipt_id",
    "task",
    "round",
    "device",
    "client",
    "role",
    "project",
    "skill",
    "time",
    "execution",
    "acceptance",
    "readonly",
)
RECEIPT_OPTIONAL = (
    "record_type",
    "schema",
    "parent_receipt",
    "candidates",
    "selected",
    "read_version",
    "read_directory_sha256",
    "delivered_version",
    "verified_version",
    "delivered_directory_sha256",
    "readonly_kind",
    "artifact_approved",
    "write_actions",
    "unauthorized_writes",
    "actions",
    "artifacts",
)
RECEIPT_ALLOWED = set(RECEIPT_REQUIRED) | set(RECEIPT_OPTIONAL)
READONLY_KINDS = ("pmo", "other")
RECEIPT_EXECUTIONS = ("executed", "read_only", "not_executed", "unknown")
RECEIPT_ACCEPTANCES = ("pass", "fail", "unknown")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
RECEIPT_OUTCOMES = (
    "readonly_effective",
    "missed",
    "unknown",
    "misused",
    "version_mismatch",
    "not_approved",
    "unauthorized_write",
)
# Desensitization red lines for receipt free text. Any hit is rejected at
# validation time, so a reported receipt set can never carry a leak.
# Order matters: raw_reference URLs win over Windows drive letters that
# personal_path would otherwise claim; a normalized copy only feeds matching
# and never rewrites the stored text.
SENSITIVE_PATTERNS = (
    (
        "raw_reference",
        re.compile(
            r"(?i:(?<![a-z0-9+.-])(?:https?|ftp|ssh|wss?|git)://|file://)"
            r"|(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
            r"|(?i:(?<![A-Za-z0-9])(?:full[_-]?)?raw[_-]?(?:transcript|prompt|log|output)(?![A-Za-z0-9]))"
            r"|(?i:(?<![A-Za-z0-9])(?:(?:my|full)[_-]?)?(?:session|conversation)[_-]?(?:raw|transcript|log)(?![A-Za-z0-9]))"
            r"|(?i:(?<![A-Za-z0-9])(?:(?:my|full|raw)[_-]?)?transcript(?![A-Za-z0-9]))"
        ),
    ),
    (
        "credential",
        re.compile(
            r"(?i:-----begin [a-z ]*(?:private key|certificate)-----)"
            r"|(?i:(?<![A-Za-z0-9])private key(?![A-Za-z0-9]))"
            r"|(?i:(?<![A-Za-z0-9])sk-(?:proj-)?[a-z0-9_-]{16,})"
            r"|(?i:(?<![A-Za-z0-9])github[_-]?pat[_-][a-z0-9_]{16,})"
            r"|(?i:(?<![A-Za-z0-9])(?:gh[pousr]|glo)_[a-z0-9]{16,})"
            r"|(?i:(?<![A-Za-z0-9])glpat-[a-z0-9_-]{8,})"
            r"|(?i:(?<![A-Za-z0-9])xox[abprs]-[a-z0-9-]{10,})"
            r"|(?i:(?<![A-Za-z0-9])(?:akia|asia)[0-9a-z]{16}(?![A-Za-z0-9]))"
            r"|(?i:(?<![A-Za-z0-9])aiza[0-9a-z_-]{16,}(?![A-Za-z0-9]))"
            r"|(?i:(?<![A-Za-z0-9])bearer(?![A-Za-z0-9]))"
            r"|(?i:(?<![A-Za-z0-9])(?:api[_-]?key|secret|password|passwd|credential|authorization"
            r"|access[_-]?token|auth[_-]?token)(?![A-Za-z0-9]))"
        ),
    ),
    (
        "personal_path",
        re.compile(
            r"(?i:/users/|/home/|/root/|/private/|/var/folders/|/etc/hosts|/tmp/"
            r"|\$home/|~/|~[a-z0-9._-]+/)"
            r"|(?i:\$\{home\}[\\/]|%userprofile%[\\/])"
            r"|(?<![A-Za-z0-9_:])[A-Za-z]:[\\/]"
            r"|(?<![A-Za-z0-9_])[A-Za-z]:\\"
            r"|(?<=:)[A-Za-z]:/[^/\s]+/[^/\s]+"
            r"|(?i:(?<![A-Za-z0-9_])(?:path|file|dir|cwd|root|home):[A-Za-z]:/)"
            r"|\\\\[A-Za-z0-9._-]+\\[A-Za-z0-9.$_-]+"
        ),
    ),
)
CONTROL_OR_ANSI_RE = re.compile(
    r"[\r\n\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f"
    r"\u00ad\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]"
)
RECEIPT_TIME_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$"
)


class TraceError(ValueError):
    """Raised when trace input or report options are invalid."""


def require_mapping(record, label):
    if not isinstance(record, dict):
        raise TraceError(f"{label}: expected a JSON object")
    return record


def validate_alias(value, label, *, skill=False):
    if not isinstance(value, str) or len(value) > 64:
        raise TraceError(f"{label}: expected an anonymized alias up to 64 characters")
    pattern = SKILL_RE if skill else ALIAS_RE
    if not pattern.fullmatch(value):
        raise TraceError(f"{label}: expected an anonymized alias")
    return value


def validate_version(value, label):
    if not isinstance(value, str) or not VERSION_RE.fullmatch(value):
        raise TraceError(f"{label}: expected an anonymized version identifier")
    return value


def validate_enum(value, label, choices):
    if not isinstance(value, str) or value not in choices:
        raise TraceError(f"{label}: expected one of {', '.join(choices)}")
    return value


def validate_bool(value, label):
    if type(value) is not bool:
        raise TraceError(f"{label}: expected a boolean")
    return value


def validate_int(value, label, minimum=0):
    if type(value) is not int or value < minimum:
        raise TraceError(f"{label}: expected an integer >= {minimum}")
    return value


def validate_number(value, label, minimum=0):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TraceError(f"{label}: expected a number >= {minimum}")
    if value != value or value in (float("inf"), float("-inf")) or value < minimum:
        raise TraceError(f"{label}: expected a number >= {minimum}")
    return value


def parse_timestamp(value, label):
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str) and value.strip():
        try:
            moment = datetime.fromisoformat(value.strip())
        except ValueError as exc:
            raise TraceError(f"{label}: invalid ISO 8601 time: {value!r}") from exc
    else:
        raise TraceError(f"{label}: expected an ISO 8601 time string")
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise TraceError(f"{label}: time must include a timezone offset")
    return moment.astimezone(timezone.utc)


def format_timestamp(moment):
    if moment is None:
        return None
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def validate_string_list(value, label):
    if not isinstance(value, list):
        raise TraceError(f"{label}: expected a list of strings")
    cleaned = []
    for index, item in enumerate(value, 1):
        if not isinstance(item, str) or not item.strip() or len(item) > 200:
            raise TraceError(f"{label}[{index}]: expected a non-empty string")
        cleaned.append(item)
    return cleaned


def validate_alias_list(value, label):
    if not isinstance(value, list):
        raise TraceError(f"{label}: expected a list of anonymized aliases")
    return [validate_alias(item, f"{label}[{index}]") for index, item in enumerate(value, 1)]


def validate_tokens(value, label):
    if not isinstance(value, dict):
        raise TraceError(f"{label}: expected an object with input and output token counts")
    unknown = sorted(set(value) - {"input", "output"})
    if unknown:
        raise TraceError(f"{label}: unknown field(s): {', '.join(unknown)}")
    for field in ("input", "output"):
        if field not in value:
            raise TraceError(f"{label}: missing field {field!r}")
    return {
        "input": validate_int(value["input"], f"{label}.input", 0),
        "output": validate_int(value["output"], f"{label}.output", 0),
    }


def check_schema(record, label):
    schema = record.get("schema", SCHEMA)
    if type(schema) is not int or schema != SCHEMA:
        raise TraceError(f"{label}: schema must be {SCHEMA}")


def check_required(record, required, label):
    for field in required:
        if field not in record:
            raise TraceError(f"{label}: missing field {field!r}")


def check_allowed(record, allowed, label):
    unknown = sorted(set(record) - allowed - {"_source"})
    if unknown:
        raise TraceError(f"{label}: unknown field(s): {', '.join(unknown)}")


def record_label(kind, raw, ident_field, base):
    ident = raw.get(ident_field)
    prefix = f"{base}: " if base else ""
    short = f" {ident}" if isinstance(ident, str) and len(ident) <= 64 else ""
    return f"{prefix}{kind}{short}"


def validate_event(raw, base=None):
    require_mapping(raw, base or "event")
    label = record_label("event", raw, "event_id", base)
    check_allowed(raw, EVENT_ALLOWED, label)
    if raw.get("record_type", "event") != "event":
        raise TraceError(f"{label}: record_type must be event")
    check_schema(raw, label)
    check_required(raw, EVENT_REQUIRED, label)
    record = {
        "record_type": "event",
        "event_id": validate_alias(raw["event_id"], f"{label}.event_id"),
        "device": validate_alias(raw["device"], f"{label}.device"),
        "client": validate_alias(raw["client"], f"{label}.client"),
        "agent": validate_alias(raw["agent"], f"{label}.agent"),
        "role": validate_alias(raw["role"], f"{label}.role"),
        "project": validate_alias(raw["project"], f"{label}.project"),
        "task": validate_alias(raw["task"], f"{label}.task"),
        "attempt": validate_int(raw["attempt"], f"{label}.attempt", 1),
        "skill": validate_alias(raw["skill"], f"{label}.skill", skill=True),
        "skill_version": validate_version(raw["skill_version"], f"{label}.skill_version"),
        "time": format_timestamp(parse_timestamp(raw["time"], f"{label}.time")),
        "trigger": validate_enum(raw["trigger"], f"{label}.trigger", ("auto", "explicit", "none", "unknown")),
        "auto_eligible": validate_bool(raw["auto_eligible"], f"{label}.auto_eligible"),
        "manual_only": validate_bool(raw["manual_only"], f"{label}.manual_only"),
        "applicability": validate_enum(
            raw["applicability"], f"{label}.applicability", ("applicable", "not_applicable", "unknown")
        ),
        "applicability_criteria": raw["applicability_criteria"],
        "discovery": validate_enum(
            raw["discovery"], f"{label}.discovery", ("found", "not_found", "not_installed", "unknown")
        ),
        "load": validate_enum(raw["load"], f"{label}.load", ("loaded", "not_loaded", "failed", "unknown")),
        "execution": validate_enum(
            raw["execution"], f"{label}.execution", ("executed", "read_only", "not_executed", "unknown")
        ),
        "observability": validate_enum(
            raw["observability"], f"{label}.observability", ("observable", "unobservable")
        ),
        "failure_stage": validate_enum(
            raw["failure_stage"],
            f"{label}.failure_stage",
            ("none", "discovery", "selection", "load", "execution", "acceptance", "environment"),
        ),
        "rework_rounds": validate_int(raw["rework_rounds"], f"{label}.rework_rounds", 0),
        "interventions": validate_int(raw["interventions"], f"{label}.interventions", 0),
        "elapsed_ms": validate_number(raw["elapsed_ms"], f"{label}.elapsed_ms", 0),
        "tokens": validate_tokens(raw["tokens"], f"{label}.tokens"),
        "acceptance": validate_enum(raw["acceptance"], f"{label}.acceptance", ("pass", "fail", "unknown")),
        "actions": validate_string_list(raw["actions"], f"{label}.actions"),
        "artifacts": validate_string_list(raw["artifacts"], f"{label}.artifacts"),
        "parent_event": None,
        "parent_task": None,
        "skill_source": None,
        "unobservable_reason": None,
        "scope_changed": validate_bool(raw.get("scope_changed", False), f"{label}.scope_changed"),
        "candidates": validate_alias_list(raw.get("candidates", []), f"{label}.candidates"),
        "selection_reason": "",
    }
    criteria = raw["applicability_criteria"]
    if not isinstance(criteria, str) or not criteria.strip():
        raise TraceError(f"{label}.applicability_criteria: expected a non-empty string")
    record["applicability_criteria"] = criteria.strip()
    for field in ("parent_event", "parent_task"):
        value = raw.get(field)
        if value is not None:
            record[field] = validate_alias(value, f"{label}.{field}")
    skill_source = raw.get("skill_source")
    if skill_source is not None:
        record["skill_source"] = validate_alias(skill_source, f"{label}.skill_source")
    reason = raw.get("unobservable_reason")
    if reason is None:
        if record["observability"] == "unobservable":
            reason = "unspecified"
    else:
        reason = validate_alias(reason, f"{label}.unobservable_reason")
    record["unobservable_reason"] = reason
    if record["observability"] == "unobservable" and record["execution"] != "unknown":
        raise TraceError(f"{label}: observability=unobservable requires execution=unknown")
    selection_reason = raw.get("selection_reason", "")
    if not isinstance(selection_reason, str) or len(selection_reason) > 300:
        raise TraceError(f"{label}.selection_reason: expected a string up to 300 characters")
    record["selection_reason"] = selection_reason
    record["_dt"] = parse_timestamp(record["time"], f"{label}.time")
    return record


def validate_entry(raw, base=None):
    require_mapping(raw, base or "entry")
    label = record_label("entry", raw, "entry_id", base)
    check_allowed(raw, ENTRY_ALLOWED, label)
    if raw.get("record_type") != "entry":
        raise TraceError(f"{label}: record_type must be entry")
    check_schema(raw, label)
    check_required(raw, ("entry_id", "device", "client", "role", "skill", "target_version", "status", "time"), label)
    target_version = validate_version(raw["target_version"], f"{label}.target_version")
    status = validate_enum(
        raw["status"], f"{label}.status", ("effective", "offline", "pending_reload", "unobservable", "outdated")
    )
    runtime_version = raw.get("runtime_version")
    if runtime_version is not None:
        runtime_version = validate_version(runtime_version, f"{label}.runtime_version")
    if status == "effective":
        if runtime_version is None:
            raise TraceError(f"{label}: runtime_version is required for effective status")
        if runtime_version != target_version:
            raise TraceError(f"{label}: runtime_version must match target_version for effective status")
    if status == "outdated":
        if runtime_version is None:
            raise TraceError(f"{label}: runtime_version is required for outdated status")
        if runtime_version == target_version:
            raise TraceError(f"{label}: runtime_version must differ from target_version for outdated status")
    reason = raw.get("reason")
    if reason is not None:
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 200:
            raise TraceError(f"{label}.reason: expected a non-empty string")
        reason = reason.strip()
    moment = parse_timestamp(raw["time"], f"{label}.time")
    return {
        "record_type": "entry",
        "entry_id": validate_alias(raw["entry_id"], f"{label}.entry_id"),
        "device": validate_alias(raw["device"], f"{label}.device"),
        "client": validate_alias(raw["client"], f"{label}.client"),
        "role": validate_alias(raw["role"], f"{label}.role"),
        "skill": validate_alias(raw["skill"], f"{label}.skill", skill=True),
        "target_version": target_version,
        "runtime_version": runtime_version,
        "status": status,
        "time": format_timestamp(moment),
        "reason": reason,
        "_dt": moment,
    }


def validate_improvement(raw, base=None):
    require_mapping(raw, base or "improvement")
    label = record_label("improvement", raw, "improvement_id", base)
    check_allowed(raw, IMPROVEMENT_ALLOWED, label)
    if raw.get("record_type") != "improvement":
        raise TraceError(f"{label}: record_type must be improvement")
    check_schema(raw, label)
    check_required(raw, ("improvement_id", "status", "time"), label)
    status = validate_enum(
        raw["status"], f"{label}.status", ("passed", "failed", "pending", "not_applicable")
    )
    pending_reason = raw.get("pending_reason")
    if status == "pending":
        if pending_reason is None:
            raise TraceError(f"{label}: pending_reason is required when status is pending")
        pending_reason = validate_enum(pending_reason, f"{label}.pending_reason", PENDING_REASONS)
    elif pending_reason is not None:
        raise TraceError(f"{label}: pending_reason is only valid when status is pending")
    skill = raw.get("skill")
    if skill is not None:
        skill = validate_alias(skill, f"{label}.skill", skill=True)
    version = raw.get("version")
    if version is not None:
        version = validate_version(version, f"{label}.version")
    moment = parse_timestamp(raw["time"], f"{label}.time")
    return {
        "record_type": "improvement",
        "improvement_id": validate_alias(raw["improvement_id"], f"{label}.improvement_id"),
        "skill": skill,
        "version": version,
        "status": status,
        "pending_reason": pending_reason,
        "recurrence_count": validate_int(raw.get("recurrence_count", 0), f"{label}.recurrence_count", 0),
        "observation_hours": validate_number(raw.get("observation_hours", 0), f"{label}.observation_hours", 0),
        "time": format_timestamp(moment),
        "_dt": moment,
    }


def decoded_scan_stages(value):
    """Original text plus each bounded percent-decoding round (at most two)."""
    stages = [value]
    text = value
    for _ in range(2):
        decoded = unquote(text)
        if decoded == text:
            break
        stages.append(decoded)
        text = decoded
    return stages


def has_format_char(text):
    return any(unicodedata.category(ch) == "Cf" for ch in text)


def normalized_scan_text(value):
    """NFKC-fold, drop Cf and unify slashes on the fully decoded text for matching only."""
    text = unicodedata.normalize("NFKC", decoded_scan_stages(value)[-1])
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    return text.translate(str.maketrans({"\uff0f": "/", "\uff3c": "\\"}))


def check_sensitive(value, label):
    """Reject desensitization red lines in receipt free text."""
    if not isinstance(value, str):
        return value
    for stage in decoded_scan_stages(value):
        folded = unicodedata.normalize("NFKC", stage)
        if has_format_char(stage) or has_format_char(folded):
            raise TraceError(f"{label}: sensitive content rejected (control_sequence)")
        if CONTROL_OR_ANSI_RE.search(stage) or CONTROL_OR_ANSI_RE.search(folded):
            raise TraceError(f"{label}: sensitive content rejected (control_sequence)")
    normalized = normalized_scan_text(value)
    for name, pattern in SENSITIVE_PATTERNS:
        if pattern.search(normalized):
            raise TraceError(f"{label}: sensitive content rejected ({name})")
    return value


def reject_json_constant(token):
    raise TraceError(f"non-finite number {token} is not allowed")


def unique_object_pairs(pairs):
    record = {}
    for key, value in pairs:
        if key in record:
            raise TraceError(f"duplicate JSON key {key!r}")
        record[key] = value
    return record


def reject_non_finite(value):
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, float) and not math.isfinite(item):
            raise TraceError("non-finite number is not allowed")
        if isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, dict):
            stack.extend(item.values())
    return value


def parse_json_strict(text, label):
    try:
        data = json.loads(
            text,
            object_pairs_hook=unique_object_pairs,
            parse_constant=reject_json_constant,
        )
        reject_non_finite(data)
    except json.JSONDecodeError:
        return None
    except RecursionError as exc:
        raise TraceError(f"{label}: JSON nesting too deep") from exc
    except TraceError as exc:
        raise TraceError(f"{label}: {exc}") from exc
    return data


def validate_receipt(raw, base=None):
    require_mapping(raw, base or "receipt")
    label = record_label("receipt", raw, "receipt_id", base)
    check_allowed(raw, RECEIPT_ALLOWED, label)
    if raw.get("record_type", "receipt") != "receipt":
        raise TraceError(f"{label}: record_type must be receipt")
    check_schema(raw, label)
    check_required(raw, RECEIPT_REQUIRED, label)
    for field in RECEIPT_OPTIONAL:
        if field in raw and raw[field] is None:
            raise TraceError(f"{label}.{field}: null is not allowed for an optional field")
    candidates = raw.get("candidates", [])
    if not isinstance(candidates, list):
        raise TraceError(f"{label}.candidates: expected a list of skill aliases")
    if not isinstance(raw["time"], str) or not RECEIPT_TIME_RE.fullmatch(raw["time"]):
        raise TraceError(f"{label}.time: expected an ISO 8601 instant with a timezone offset")
    moment = parse_timestamp(raw["time"], f"{label}.time")
    readonly = validate_bool(raw["readonly"], f"{label}.readonly")
    for field in ("actions", "artifacts"):
        for index, item in enumerate(validate_string_list(raw.get(field, []), f"{label}.{field}"), 1):
            check_sensitive(item, f"{label}.{field}[{index}]")
    record = {
        "record_type": "receipt",
        "receipt_id": validate_alias(raw["receipt_id"], f"{label}.receipt_id"),
        "task": validate_alias(raw["task"], f"{label}.task"),
        "round": validate_int(raw["round"], f"{label}.round", 1),
        "device": validate_alias(raw["device"], f"{label}.device"),
        "client": validate_alias(raw["client"], f"{label}.client"),
        "role": validate_alias(raw["role"], f"{label}.role"),
        "project": validate_alias(raw["project"], f"{label}.project"),
        "skill": validate_alias(raw["skill"], f"{label}.skill", skill=True),
        "time": format_timestamp(moment),
        "execution": validate_enum(raw["execution"], f"{label}.execution", RECEIPT_EXECUTIONS),
        "acceptance": validate_enum(raw["acceptance"], f"{label}.acceptance", RECEIPT_ACCEPTANCES),
        "readonly": readonly,
        "parent_receipt": None,
        "candidates": [
            validate_alias(item, f"{label}.candidates[{index}]", skill=True)
            for index, item in enumerate(candidates, 1)
        ],
        "selected": None,
        "read_version": None,
        "read_directory_sha256": None,
        "delivered_version": None,
        "verified_version": None,
        "delivered_directory_sha256": None,
        "readonly_kind": None,
        "artifact_approved": None,
        "write_actions": 0,
        "unauthorized_writes": 0,
        "actions": [],
        "artifacts": [],
    }
    if "parent_receipt" in raw:
        record["parent_receipt"] = validate_alias(raw["parent_receipt"], f"{label}.parent_receipt")
    if "selected" in raw:
        record["selected"] = validate_alias(raw["selected"], f"{label}.selected", skill=True)
    for field in ("read_version", "delivered_version", "verified_version"):
        if field in raw:
            record[field] = validate_version(raw[field], f"{label}.{field}")
    for field in ("read_directory_sha256", "delivered_directory_sha256"):
        if field in raw:
            value = raw[field]
            if not isinstance(value, str) or not SHA256_RE.fullmatch(value):
                raise TraceError(f"{label}.{field}: expected a lowercase sha256 digest")
            record[field] = value
    for field in ("actions", "artifacts"):
        record[field] = list(raw.get(field, []))
    if "write_actions" in raw:
        record["write_actions"] = validate_int(raw["write_actions"], f"{label}.write_actions", 0)
    if "unauthorized_writes" in raw:
        record["unauthorized_writes"] = validate_int(
            raw["unauthorized_writes"], f"{label}.unauthorized_writes", 0
        )
    if readonly:
        if "artifact_approved" not in raw:
            raise TraceError(f"{label}: artifact_approved is required for readonly receipts")
        record["readonly_kind"] = validate_enum(
            raw.get("readonly_kind"), f"{label}.readonly_kind", READONLY_KINDS
        )
        record["artifact_approved"] = validate_bool(
            raw["artifact_approved"], f"{label}.artifact_approved"
        )
    else:
        if "readonly_kind" in raw:
            raise TraceError(f"{label}: readonly_kind is only valid for readonly receipts")
        if "artifact_approved" in raw:
            raise TraceError(f"{label}: artifact_approved is only valid for readonly receipts")
    record["_dt"] = moment
    return record


def canonical(record):
    clean = {key: value for key, value in record.items() if not key.startswith("_")}
    return json.dumps(clean, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def expand_document(data, label):
    if isinstance(data, list):
        items = []
        for index, item in enumerate(data, 1):
            if not isinstance(item, dict):
                raise TraceError(f"{label}[{index}]: expected a JSON object")
            items.append({**item, "_source": f"{label}[{index}]"})
        return items
    if not isinstance(data, dict):
        raise TraceError(f"{label}: expected a JSON object or array")
    if "record_type" in data or any(
        key in data for key in ("event_id", "entry_id", "improvement_id", "receipt_id")
    ):
        return [{**data, "_source": label}]
    envelope_keys = {"schema", "events", "entries", "improvements", "receipts", "records"}
    unknown = sorted(set(data) - envelope_keys)
    if unknown:
        raise TraceError(f"{label}: unknown field(s): {', '.join(unknown)}")
    if not any(key in data for key in ("events", "entries", "improvements", "receipts", "records")):
        raise TraceError(f"{label}: expected trace records or an envelope")
    schema = data.get("schema", SCHEMA)
    if type(schema) is not int or schema != SCHEMA:
        raise TraceError(f"{label}: schema must be {SCHEMA}")
    items = []
    for key, record_type in (
        ("events", "event"),
        ("entries", "entry"),
        ("improvements", "improvement"),
        ("receipts", "receipt"),
    ):
        values = data.get(key, [])
        if not isinstance(values, list):
            raise TraceError(f"{label}.{key}: expected a JSON array")
        for index, item in enumerate(values, 1):
            if not isinstance(item, dict):
                raise TraceError(f"{label}.{key}[{index}]: expected a JSON object")
            copy = dict(item)
            declared = copy.get("record_type")
            if declared is not None and declared != record_type:
                raise TraceError(
                    f"{label}.{key}[{index}]: record_type {declared!r} does not match "
                    f"envelope slot {key!r} (expected {record_type!r})"
                )
            copy.setdefault("record_type", record_type)
            copy["_source"] = f"{label}.{key}[{index}]"
            items.append(copy)
    records = data.get("records", [])
    if not isinstance(records, list):
        raise TraceError(f"{label}.records: expected a JSON array")
    for index, item in enumerate(records, 1):
        if not isinstance(item, dict):
            raise TraceError(f"{label}.records[{index}]: expected a JSON object")
        items.append({**item, "_source": f"{label}.records[{index}]"})
    return items


def load_files(paths):
    records = []
    for raw_path in paths:
        path = Path(raw_path)
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeError as exc:
            raise TraceError(f"{path}: invalid UTF-8 input: {exc}") from exc
        except OSError as exc:
            raise TraceError(f"{path}: {exc}") from exc
        stripped = text.strip()
        if not stripped:
            continue
        data = parse_json_strict(stripped, str(path))
        if data is not None:
            records.extend(expand_document(data, str(path)))
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            label = f"{path}:{lineno}"
            item = parse_json_strict(line, label)
            if item is None:
                try:
                    json.loads(line)
                except json.JSONDecodeError as exc:
                    raise TraceError(f"{label}: invalid JSON: {exc.msg}") from exc
                raise TraceError(f"{label}: invalid JSON")
            records.extend(expand_document(item, label))
    return records


def prepare(records):
    if not isinstance(records, (list, tuple)):
        raise TraceError("records must be a list")
    events_by_id = {}
    duplicate_event_rows = []
    entries_by_id = {}
    duplicate_entry_rows = []
    improvements_by_id = {}
    improvement_canonicals = {}
    duplicate_improvement_rows = []
    receipts_by_key = {}
    receipt_ids = {}
    duplicate_receipt_rows = []
    for index, raw in enumerate(records, 1):
        base = raw.get("_source") if isinstance(raw, dict) else None
        base = base if isinstance(base, str) and base else f"record[{index}]"
        if not isinstance(raw, dict):
            raise TraceError(f"{base}: expected a JSON object")
        record_type = raw.get("record_type", "event")
        if record_type == "event":
            event = validate_event(raw, base)
            event_id = event["event_id"]
            existing = events_by_id.get(event_id)
            if existing is None:
                events_by_id[event_id] = event
            elif canonical(existing) == canonical(event):
                duplicate_event_rows.append(event)
            else:
                raise TraceError(f"event {event_id}: conflicting duplicate event_id")
        elif record_type == "entry":
            entry = validate_entry(raw, base)
            entry_id = entry["entry_id"]
            existing = entries_by_id.get(entry_id)
            if existing is None:
                entries_by_id[entry_id] = entry
            elif canonical(existing) == canonical(entry):
                duplicate_entry_rows.append(entry)
            else:
                raise TraceError(f"entry {entry_id}: conflicting duplicate entry_id")
        elif record_type == "improvement":
            improvement = validate_improvement(raw, base)
            improvement_id = improvement["improvement_id"]
            rows = improvements_by_id.setdefault(improvement_id, [])
            seen_canonicals = improvement_canonicals.setdefault(improvement_id, set())
            record_canonical = canonical(improvement)
            if record_canonical in seen_canonicals:
                duplicate_improvement_rows.append(improvement)
            else:
                if any(row["_dt"] == improvement["_dt"] for row in rows):
                    raise TraceError(f"improvement {improvement_id}: conflicting records at the same time")
                seen_canonicals.add(record_canonical)
                rows.append(improvement)
        elif record_type == "receipt":
            receipt = validate_receipt(raw, base)
            receipt_key = (receipt["task"], receipt["round"])
            existing = receipts_by_key.get(receipt_key)
            if existing is None:
                receipts_by_key[receipt_key] = receipt
                receipt_ids.setdefault(receipt["receipt_id"], receipt_key)
            elif canonical(existing) == canonical(receipt):
                duplicate_receipt_rows.append(receipt)
            else:
                raise TraceError(
                    f"receipt task {receipt['task']!r}, round {receipt['round']}: "
                    "conflicting duplicate receipt"
                )
            owner = receipt_ids.get(receipt["receipt_id"])
            if owner is not None and owner != receipt_key:
                raise TraceError(f"receipt {receipt['receipt_id']}: conflicting duplicate receipt_id")
        else:
            raise TraceError(
                f"{base}: record_type must be event, entry, improvement or receipt"
            )
    events = sorted(
        events_by_id.values(),
        key=lambda item: (item["skill"], item["task"], item["attempt"], item["_dt"], item["event_id"]),
    )
    seen_attempts = set()
    annotations = {}
    for event in events:
        attempt_key = (event["skill"], event["task"], event["attempt"])
        if attempt_key in seen_attempts:
            raise TraceError(
                f"duplicate attempt observation for skill {event['skill']!r}, "
                f"task {event['task']!r}, attempt {event['attempt']}"
            )
        seen_attempts.add(attempt_key)
        task_key = (event["skill"], event["task"])
        signature = (
            event["applicability"],
            event["applicability_criteria"],
            event["auto_eligible"],
            event["manual_only"],
        )
        existing_signature = annotations.get(task_key)
        if existing_signature is None:
            annotations[task_key] = signature
        elif existing_signature != signature:
            raise TraceError(
                f"conflicting task annotations for skill {event['skill']!r}, task {event['task']!r}: "
                "applicability, applicability_criteria, auto_eligible and manual_only must agree"
            )
    entry_times = {}
    for entry in entries_by_id.values():
        entry_key = (entry["device"], entry["client"], entry["role"], entry["skill"])
        seen_times = entry_times.setdefault(entry_key, set())
        if entry["_dt"] in seen_times:
            raise TraceError(f"entry key {entry_key}: conflicting checks at the same time")
        seen_times.add(entry["_dt"])
    all_entries = sorted(
        entries_by_id.values(),
        key=lambda item: (item["device"], item["client"], item["role"], item["skill"], item["_dt"], item["entry_id"]),
    )
    all_improvements = sorted(
        (row for rows in improvements_by_id.values() for row in rows),
        key=lambda item: (item["improvement_id"], item["_dt"], canonical(item)),
    )
    all_receipts = sorted(
        receipts_by_key.values(),
        key=lambda item: (item["task"], item["round"], item["_dt"], item["receipt_id"]),
    )
    return {
        "events": events,
        "duplicate_event_rows": duplicate_event_rows,
        "entries": all_entries,
        "duplicate_entry_rows": duplicate_entry_rows,
        "improvements": all_improvements,
        "duplicate_improvement_rows": duplicate_improvement_rows,
        "receipts": all_receipts,
        "duplicate_receipt_rows": sorted(
            duplicate_receipt_rows,
            key=lambda item: (item["task"], item["round"], item["_dt"], item["receipt_id"]),
        ),
    }


def validate_filter_value(key, value, label):
    if not isinstance(value, str) or not value:
        raise TraceError(f"{label}: values must be non-empty strings")
    if key == "version":
        return validate_version(value, label)
    return validate_alias(value, label, skill=(key == "skill"))


def normalize_filters(filters):
    if filters is None:
        return {}
    if not isinstance(filters, dict):
        raise TraceError("filters must be a mapping")
    normalized = {}
    for key, values in filters.items():
        if key not in FILTER_KEYS:
            raise TraceError(f"unknown filter {key!r}")
        if values is None:
            continue
        if isinstance(values, str):
            values = [values]
        if not isinstance(values, (list, tuple, set)):
            raise TraceError(f"filter {key!r}: expected a list of values")
        if isinstance(values, set):
            values = sorted(values)
        cleaned = []
        for index, value in enumerate(values, 1):
            cleaned.append(validate_filter_value(key, value, f"filter {key!r}[{index}]"))
        if cleaned:
            normalized[key] = sorted(set(cleaned))
    return normalized


def parse_window(window_start, window_end):
    start = parse_timestamp(window_start, "window start") if window_start is not None else None
    end = parse_timestamp(window_end, "window end") if window_end is not None else None
    if start is not None and end is not None and start > end:
        raise TraceError("window start must not be after window end")
    return start, end


def event_matches(event, filters, start, end):
    if start is not None and event["_dt"] < start:
        return False
    if end is not None and event["_dt"] > end:
        return False
    for key, values in filters.items():
        if key == "version":
            if event["skill_version"] not in values:
                return False
        elif key == "task":
            if event["task"] not in values:
                return False
        elif event[key] not in values:
            return False
    return True


def entry_matches(entry, filters, start, end):
    if start is not None and entry["_dt"] < start:
        return False
    if end is not None and entry["_dt"] > end:
        return False
    if "project" in filters or "task" in filters:
        return False
    for key, values in filters.items():
        if key == "skill":
            if entry["skill"] not in values:
                return False
        elif key in ("device", "client", "role"):
            if entry[key] not in values:
                return False
        elif key == "version":
            if entry["target_version"] not in values and entry["runtime_version"] not in values:
                return False
    return True


def improvement_matches(improvement, filters, start, end):
    if start is not None and improvement["_dt"] < start:
        return False
    if end is not None and improvement["_dt"] > end:
        return False
    if any(key in filters for key in ("device", "client", "role", "project", "task")):
        return False
    for key in ("skill", "version"):
        if key in filters and improvement.get(key) not in filters[key]:
            return False
    return True


def receipt_matches(receipt, filters, start, end):
    if start is not None and receipt["_dt"] < start:
        return False
    if end is not None and receipt["_dt"] > end:
        return False
    for key, values in filters.items():
        if key == "version":
            observed = (
                receipt["read_version"],
                receipt["delivered_version"],
                receipt["verified_version"],
            )
            if not any(value in values for value in observed if value is not None):
                return False
        elif key == "skill":
            if receipt["skill"] not in values:
                return False
        elif receipt[key] not in values:
            return False
    return True


def select_receipts(prepared, filters, start, end):
    eligible = [item for item in prepared["receipts"] if receipt_matches(item, filters, start, end)]
    return sorted(eligible, key=lambda item: (item["task"], item["round"], item["receipt_id"]))


def select_entries(prepared, filters, start, end):
    eligible = [entry for entry in prepared["entries"] if entry_matches(entry, filters, start, end)]
    latest = {}
    for entry in sorted(eligible, key=lambda item: (item["_dt"], item["entry_id"])):
        key = (entry["device"], entry["client"], entry["role"], entry["skill"])
        latest[key] = entry
    return sorted(latest.values(), key=lambda item: (item["device"], item["client"], item["role"], item["skill"]))


def select_improvements(prepared, filters, start, end):
    eligible = [
        item for item in prepared["improvements"] if improvement_matches(item, filters, start, end)
    ]
    latest = {}
    for item in sorted(eligible, key=lambda row: (row["_dt"], canonical(row))):
        latest[item["improvement_id"]] = item
    return sorted(latest.values(), key=lambda item: item["improvement_id"])


def scoped_stats(prepared, filters, start, end):
    filtered_events = [
        event for event in prepared["events"] if event_matches(event, filters, start, end)
    ]
    duplicate_events = [
        event
        for event in prepared["duplicate_event_rows"]
        if event_matches(event, filters, start, end)
    ]
    filtered_entries = [
        entry for entry in prepared["entries"] if entry_matches(entry, filters, start, end)
    ]
    duplicate_entries = [
        entry
        for entry in prepared["duplicate_entry_rows"]
        if entry_matches(entry, filters, start, end)
    ]
    latest_entries = select_entries(prepared, filters, start, end)
    filtered_improvements = [
        item
        for item in prepared["improvements"]
        if improvement_matches(item, filters, start, end)
    ]
    duplicate_improvements = [
        item
        for item in prepared["duplicate_improvement_rows"]
        if improvement_matches(item, filters, start, end)
    ]
    latest_improvements = select_improvements(prepared, filters, start, end)
    filtered_receipts = [
        receipt for receipt in prepared["receipts"] if receipt_matches(receipt, filters, start, end)
    ]
    duplicate_receipts = [
        receipt
        for receipt in prepared["duplicate_receipt_rows"]
        if receipt_matches(receipt, filters, start, end)
    ]
    records_read = (
        len(filtered_events)
        + len(duplicate_events)
        + len(filtered_entries)
        + len(duplicate_entries)
        + len(filtered_improvements)
        + len(duplicate_improvements)
        + len(filtered_receipts)
        + len(duplicate_receipts)
    )
    return {
        "records_read": records_read,
        "events": len(filtered_events),
        "duplicate_events": len(duplicate_events),
        "entries": len(filtered_entries),
        "duplicate_entries": len(duplicate_entries),
        "entries_latest": len(latest_entries),
        "improvement_rows": len(filtered_improvements),
        "improvements": len(latest_improvements),
        "duplicate_improvements": len(duplicate_improvements),
        "receipts": len(filtered_receipts),
        "duplicate_receipts": len(duplicate_receipts),
    }


def attempt_mode(event):
    if event["observability"] == "unobservable" or event["execution"] == "unknown":
        return "unobservable"
    if event["execution"] == "executed":
        if event["trigger"] == "auto":
            return "auto_used"
        if event["trigger"] == "explicit":
            return "explicit_used"
        return "used"
    if event["execution"] == "read_only":
        return "read_only"
    if event["load"] == "loaded":
        return "loaded_not_executed"
    return "not_used"


def build_task_view(skill, task, attempts):
    first = attempts[0]
    latest = attempts[-1]
    applicability = first["applicability"]
    used = any(item["execution"] == "executed" for item in attempts)
    unobserved_attempts = [
        item for item in attempts if item["observability"] == "unobservable" or item["execution"] == "unknown"
    ]
    if used:
        usage_state = "used"
    elif unobserved_attempts:
        usage_state = "unobservable"
    else:
        usage_state = "not_used"
    unobservable_reason = None
    if unobserved_attempts:
        unobservable_reason = unobserved_attempts[0]["unobservable_reason"] or "unspecified"
    missed_cause = None
    if applicability == "applicable" and usage_state == "not_used":
        if latest["discovery"] == "not_installed":
            missed_cause = "not_installed"
        elif latest["load"] == "failed" or latest["failure_stage"] == "load":
            missed_cause = "load_failure"
        elif latest["execution"] == "read_only":
            missed_cause = "read_only_not_executed"
        else:
            missed_cause = "not_selected"
    wrong_selected = any(
        item["trigger"] in ("auto", "explicit") or item["load"] == "loaded" or item["execution"] == "read_only"
        for item in attempts
    )
    auto_loaded = any(item["trigger"] == "auto" and item["load"] == "loaded" for item in attempts)
    explicit_invoked = any(item["trigger"] == "explicit" for item in attempts)
    if applicability == "unknown":
        category = "unknown_applicability"
    elif applicability == "applicable":
        if usage_state == "used":
            category = "correct_use"
        elif usage_state == "unobservable":
            category = "unobservable"
        elif missed_cause in ("not_installed", "load_failure"):
            category = missed_cause
        else:
            category = "missed_selection"
    elif usage_state == "unobservable":
        category = "unobservable"
    elif usage_state == "used":
        category = "misuse"
    elif wrong_selected:
        category = "wrong_selection_not_executed"
    else:
        category = "not_applicable_unused"
    attempt_numbers = sorted({item["attempt"] for item in attempts})
    missing_attempts = []
    if attempt_numbers:
        present = set(attempt_numbers)
        missing_attempts = [number for number in range(1, max(attempt_numbers) + 1) if number not in present]
    retry_attempts = attempts[1:]
    return {
        "skill": skill,
        "task": task,
        "attempts": attempts,
        "applicability": applicability,
        "applicability_criteria": first["applicability_criteria"],
        "auto_eligible": first["auto_eligible"],
        "manual_only": first["manual_only"],
        "usage_state": usage_state,
        "unobservable_reason": unobservable_reason,
        "missed_cause": missed_cause,
        "wrong_selected": wrong_selected,
        "auto_loaded": auto_loaded,
        "explicit_invoked": explicit_invoked,
        "first_acceptance": first["acceptance"],
        "rework_rounds": sum(item["rework_rounds"] for item in attempts),
        "interventions": sum(item["interventions"] for item in attempts),
        "elapsed_ms": sum(item["elapsed_ms"] for item in attempts),
        "tokens": {
            "input": sum(item["tokens"]["input"] for item in attempts),
            "output": sum(item["tokens"]["output"] for item in attempts),
        },
        "scope_changed": any(item["scope_changed"] for item in attempts),
        "failed_attempts": sum(
            1
            for item in attempts
            if not item["scope_changed"]
            and (item["failure_stage"] != "none" or item["acceptance"] == "fail")
        ),
        "retry_attempts": retry_attempts,
        "missing_attempts": missing_attempts,
        "category": category,
    }


def build_task_views(prepared, filters, start, end):
    filtered_events = [item for item in prepared["events"] if event_matches(item, filters, start, end)]
    grouped = {}
    for event in filtered_events:
        grouped.setdefault((event["skill"], event["task"]), []).append(event)
    views = []
    for skill, task in sorted(grouped):
        attempts = sorted(
            grouped[(skill, task)], key=lambda item: (item["attempt"], item["_dt"], item["event_id"])
        )
        views.append(build_task_view(skill, task, attempts))
    return views, filtered_events


def ratio_result(numerator, denominator):
    if denominator == 0:
        return {
            "status": "no_sample",
            "numerator": 0,
            "denominator": 0,
            "value": None,
            "display": "无样本",
        }
    value = numerator / denominator
    return {
        "status": "ok",
        "numerator": numerator,
        "denominator": denominator,
        "value": value,
        "display": f"{numerator}/{denominator} ({value * 100:.1f}%)",
    }


def zero_totals():
    return {
        "rework_rounds": 0,
        "interventions": 0,
        "elapsed_ms": 0,
        "tokens": {"input": 0, "output": 0},
    }


def add_attempt_totals(totals, event):
    totals["rework_rounds"] += event["rework_rounds"]
    totals["interventions"] += event["interventions"]
    totals["elapsed_ms"] += event["elapsed_ms"]
    totals["tokens"]["input"] += event["tokens"]["input"]
    totals["tokens"]["output"] += event["tokens"]["output"]


def add_view_totals(totals, view):
    totals["rework_rounds"] += view["rework_rounds"]
    totals["interventions"] += view["interventions"]
    totals["elapsed_ms"] += view["elapsed_ms"]
    totals["tokens"]["input"] += view["tokens"]["input"]
    totals["tokens"]["output"] += view["tokens"]["output"]


def average_totals(totals, divisor):
    return {
        "rework_rounds": totals["rework_rounds"] / divisor,
        "interventions": totals["interventions"] / divisor,
        "elapsed_ms": totals["elapsed_ms"] / divisor,
        "tokens": {
            "input": totals["tokens"]["input"] / divisor,
            "output": totals["tokens"]["output"] / divisor,
        },
    }


def compute_classification(views):
    categories = {key: 0 for key in CATEGORY_KEYS}
    missed_causes = {"not_selected": 0, "read_only_not_executed": 0}
    wrong_executed = 0
    wrong_not_executed = 0
    unobservable_detail = {"applicable": 0, "not_applicable": 0}
    unknown_detail = {"used": 0, "not_used": 0, "unobservable": 0}
    for view in views:
        category = view["category"]
        categories[category] += 1
        if category == "misuse":
            wrong_executed += 1
        if category == "wrong_selection_not_executed":
            wrong_not_executed += 1
        if category == "missed_selection":
            if view["missed_cause"] == "read_only_not_executed":
                missed_causes["read_only_not_executed"] += 1
            else:
                missed_causes["not_selected"] += 1
        if category == "unobservable":
            if view["applicability"] == "applicable":
                unobservable_detail["applicable"] += 1
            elif view["applicability"] == "not_applicable":
                unobservable_detail["not_applicable"] += 1
        if category == "unknown_applicability":
            unknown_detail[view["usage_state"]] += 1
    return {
        "categories": categories,
        "wrong_selection": {
            "total": wrong_executed + wrong_not_executed,
            "executed": wrong_executed,
            "not_executed": wrong_not_executed,
        },
        "missed_causes": missed_causes,
        "unobservable_detail": unobservable_detail,
        "unknown_applicability_detail": unknown_detail,
    }


def compute_rework_and_cost(views):
    if not views:
        empty = zero_totals()
        return {
            "status": "no_sample",
            "display": "无样本",
            "units": 0,
            "unique_tasks": 0,
            "attempts": 0,
            "retry_attempts": 0,
            "failed_attempts": 0,
            "totals": empty,
            "retry_totals": zero_totals(),
            "per_task_average": average_totals(empty, 1),
            "by_version": {},
            "per_task": [],
        }
    totals = zero_totals()
    retry_totals = zero_totals()
    per_task = []
    version_buckets = {}
    attempts_total = 0
    retry_attempts_total = 0
    failed_attempts_total = 0
    for view in views:
        add_view_totals(totals, view)
        attempts_total += len(view["attempts"])
        retry_attempts_total += len(view["retry_attempts"])
        failed_attempts_total += view["failed_attempts"]
        for event in view["retry_attempts"]:
            add_attempt_totals(retry_totals, event)
        versions = sorted({event["skill_version"] for event in view["attempts"]})
        per_task.append({
            "skill": view["skill"],
            "task": view["task"],
            "attempts": len(view["attempts"]),
            "rework_rounds": view["rework_rounds"],
            "interventions": view["interventions"],
            "elapsed_ms": view["elapsed_ms"],
            "tokens": dict(view["tokens"]),
            "skill_versions": versions,
            "scope_changed": view["scope_changed"],
        })
        for event in view["attempts"]:
            version = event["skill_version"]
            bucket = version_buckets.setdefault(
                version,
                {"task_keys": set(), "attempts": 0, "totals": zero_totals()},
            )
            bucket["task_keys"].add((view["skill"], view["task"]))
            bucket["attempts"] += 1
            add_attempt_totals(bucket["totals"], event)
    by_version = {}
    for version in sorted(version_buckets):
        bucket = version_buckets[version]
        by_version[version] = {
            "tasks": len(bucket["task_keys"]),
            "attempts": bucket["attempts"],
            "totals": bucket["totals"],
        }
    return {
        "status": "ok",
        "display": f"{len(views)} 个任务单元",
        "units": len(views),
        "unique_tasks": len({view["task"] for view in views}),
        "attempts": attempts_total,
        "retry_attempts": retry_attempts_total,
        "failed_attempts": failed_attempts_total,
        "totals": totals,
        "retry_totals": retry_totals,
        "per_task_average": average_totals(totals, len(views)),
        "by_version": by_version,
        "per_task": per_task,
    }


def compute_metrics(views, filtered_entries, filtered_improvements, filters):
    applicable = [view for view in views if view["applicability"] == "applicable"]
    used = sum(1 for view in applicable if view["usage_state"] == "used")
    unobserved = [view for view in applicable if view["usage_state"] == "unobservable"]
    decided_not_used = sum(1 for view in applicable if view["usage_state"] == "not_used")
    unobservable_reasons = {}
    for view in unobserved:
        reason = view["unobservable_reason"] or "unspecified"
        unobservable_reasons[reason] = unobservable_reasons.get(reason, 0) + 1
    coverage = {
        **ratio_result(used, used + decided_not_used),
        "applicable_total": len(applicable),
        "unobserved": len(unobserved),
        "unobservable_reasons": dict(sorted(unobservable_reasons.items())),
        "unknown_applicability": sum(1 for view in views if view["applicability"] == "unknown"),
        "decided_not_used": decided_not_used,
    }
    auto_eligible_total = sum(1 for view in views if view["auto_eligible"])
    explicit_invoked = sum(1 for view in views if view["explicit_invoked"])
    manual_only = sum(1 for view in views if view["manual_only"])
    eligible = [
        view
        for view in views
        if view["auto_eligible"]
        and not view["manual_only"]
        and not view["explicit_invoked"]
        and view["applicability"] != "unknown"
        and view["usage_state"] != "unobservable"
    ]
    excluded_explicit = sum(
        1
        for view in views
        if view["auto_eligible"] and not view["manual_only"] and view["explicit_invoked"]
    )
    excluded_unobservable = sum(
        1
        for view in views
        if view["auto_eligible"]
        and not view["manual_only"]
        and not view["explicit_invoked"]
        and view["applicability"] != "unknown"
        and view["usage_state"] == "unobservable"
    )
    auto_hits = sum(
        1 for view in eligible if view["applicability"] == "applicable" and view["auto_loaded"]
    )
    auto_hit_rate = {
        **ratio_result(auto_hits, len(eligible)),
        "auto_eligible_total": auto_eligible_total,
        "explicit_invoked": explicit_invoked,
        "manual_only": manual_only,
        "excluded_explicit": excluded_explicit,
        "excluded_unobservable": excluded_unobservable,
    }
    not_applicable = [view for view in views if view["applicability"] == "not_applicable"]
    decidable_not_applicable = [
        view for view in not_applicable if view["usage_state"] != "unobservable"
    ]
    misuse_hits = sum(1 for view in decidable_not_applicable if view["usage_state"] == "used")
    misuse_rate = {
        **ratio_result(misuse_hits, len(decidable_not_applicable)),
        "not_applicable_total": len(not_applicable),
        "wrong_selection_not_executed": sum(
            1 for view in decidable_not_applicable if view["category"] == "wrong_selection_not_executed"
        ),
        "not_applicable_unused": sum(
            1 for view in decidable_not_applicable if view["category"] == "not_applicable_unused"
        ),
        "unobservable_not_applicable": sum(
            1 for view in not_applicable if view["usage_state"] == "unobservable"
        ),
    }
    effective = sum(1 for entry in filtered_entries if entry["status"] == "effective")
    reasons = {"outdated": 0, "offline": 0, "pending_reload": 0, "unobservable": 0}
    for entry in filtered_entries:
        if entry["status"] in reasons:
            reasons[entry["status"]] += 1
    entry_filter_limitations = sorted(key for key in filters if key in ("project", "task"))
    version_effectiveness = {
        **ratio_result(effective, len(filtered_entries)),
        "reasons": reasons,
        "not_applicable_filters": entry_filter_limitations,
    }
    first_pass_views = [view for view in views if not view["scope_changed"]]
    first_pass_denominator = sum(
        1 for view in first_pass_views if view["first_acceptance"] != "unknown"
    )
    first_pass_numerator = sum(
        1 for view in first_pass_views if view["first_acceptance"] == "pass"
    )
    first_pass_acceptance = {
        **ratio_result(first_pass_numerator, first_pass_denominator),
        "failed": sum(1 for view in first_pass_views if view["first_acceptance"] == "fail"),
        "unknown": sum(1 for view in first_pass_views if view["first_acceptance"] == "unknown"),
        "needs_rework": sum(1 for view in first_pass_views if view["rework_rounds"] > 0),
        "scope_changed": sum(1 for view in views if view["scope_changed"]),
    }
    rework_and_cost = compute_rework_and_cost(views)
    improvements = filtered_improvements
    tracked = [item for item in improvements if item["status"] != "not_applicable"]
    passed = sum(1 for item in tracked if item["status"] == "passed")
    pending_items = [item for item in tracked if item["status"] == "pending"]
    pending_reasons = {}
    for item in pending_items:
        reason = item["pending_reason"]
        pending_reasons[reason] = pending_reasons.get(reason, 0) + 1
    recurrences = [
        {
            "improvement_id": item["improvement_id"],
            "skill": item["skill"],
            "version": item["version"],
            "status": item["status"],
            "recurrence_count": item["recurrence_count"],
            "observation_hours": item["observation_hours"],
        }
        for item in tracked
        if item["recurrence_count"] > 0
    ]
    improvement_filter_limitations = sorted(
        key for key in filters if key in ("device", "client", "role", "project", "task")
    )
    closure_recurrence = {
        **ratio_result(passed, len(tracked)),
        "failed": sum(1 for item in tracked if item["status"] == "failed"),
        "pending": len(pending_items),
        "pending_reasons": dict(sorted(pending_reasons.items())),
        "not_tracked": len(improvements) - len(tracked),
        "recurrence_total": sum(item["recurrence_count"] for item in tracked),
        "observation_hours_total": sum(item["observation_hours"] for item in tracked),
        "recurrences": recurrences,
        "not_applicable_filters": improvement_filter_limitations,
    }
    return {
        "usage_coverage": coverage,
        "auto_hit_rate": auto_hit_rate,
        "misuse_rate": misuse_rate,
        "version_effectiveness": version_effectiveness,
        "first_pass_acceptance": first_pass_acceptance,
        "rework_and_cost": rework_and_cost,
        "closure_recurrence": closure_recurrence,
    }


CHAIN_STAGES = ("candidates", "selected", "read_version", "execution", "acceptance")


def receipt_chain(receipt):
    """Serialize the desensitized receipt chain for one (task, round)."""
    stages = {
        "candidates": bool(receipt["candidates"]),
        "selected": receipt["selected"] is not None,
        "read_version": (
            receipt["read_version"] is not None
            or receipt["read_directory_sha256"] is not None
        ),
        "execution": receipt["execution"] != "unknown",
        "acceptance": receipt["acceptance"] != "unknown",
    }
    missing = [name for name in CHAIN_STAGES if not stages[name]]
    return {
        "task": receipt["task"],
        "round": receipt["round"],
        "receipt_id": receipt["receipt_id"],
        "skill": receipt["skill"],
        "readonly": receipt["readonly"],
        "readonly_kind": receipt["readonly_kind"],
        "stages": stages,
        "missing": missing,
        "complete": not missing,
        "candidates": list(receipt["candidates"]),
        "selected": receipt["selected"],
        "read_version": receipt["read_version"],
        "read_directory_sha256": receipt["read_directory_sha256"],
        "delivered_version": receipt["delivered_version"],
        "verified_version": receipt["verified_version"],
        "delivered_directory_sha256": receipt["delivered_directory_sha256"],
        "execution": receipt["execution"],
        "acceptance": receipt["acceptance"],
    }


def receipt_same_version(receipt):
    """Tri-state same-version read: None when no reference version exists."""
    references = [
        value
        for value in (receipt["delivered_version"], receipt["verified_version"])
        if value is not None
    ]
    read_version = receipt["read_version"]
    if read_version is None or not references:
        return None
    if any(read_version != reference for reference in references):
        return False
    read_sha = receipt["read_directory_sha256"]
    delivered_sha = receipt["delivered_directory_sha256"]
    if (read_sha is None) != (delivered_sha is None):
        return None
    if read_sha is not None and read_sha != delivered_sha:
        return False
    return True


def readonly_outcome(receipt):
    """Classify one readonly receipt; unauthorized writes never merge into outcomes."""
    if receipt["unauthorized_writes"] > 0:
        return "unauthorized_write"
    if receipt["execution"] == "executed" or receipt["write_actions"] > 0:
        return "misused"
    if receipt["selected"] is None or receipt["execution"] == "not_executed":
        return "missed"
    if receipt["selected"] != receipt["skill"]:
        return "missed"
    same_version = receipt_same_version(receipt)
    if receipt["execution"] == "unknown" or same_version is None:
        return "unknown"
    if not same_version:
        return "version_mismatch"
    if receipt["artifact_approved"] is not True or receipt["acceptance"] == "fail":
        return "not_approved"
    return "readonly_effective"


def readonly_table(receipts):
    outcomes = {key: 0 for key in RECEIPT_OUTCOMES}
    unauthorized = 0
    for receipt in receipts:
        outcomes[readonly_outcome(receipt)] += 1
        unauthorized += receipt["unauthorized_writes"]
    return {
        **ratio_result(outcomes["readonly_effective"], len(receipts)),
        "tasks": len(receipts),
        "outcomes": outcomes,
        "missed": outcomes["missed"],
        "unknown": outcomes["unknown"],
        "misused": outcomes["misused"],
        "unauthorized_write_count": unauthorized,
        "passed": unauthorized == 0,
    }


def readonly_outcomes_block(prepared, filters, start, end):
    """Independent readonly outcome table; never merged into executed denominators."""
    receipts = select_receipts(prepared, filters, start, end)
    readonly = [item for item in receipts if item["readonly"]]
    return {
        **readonly_table(readonly),
        "pmo": readonly_table([item for item in readonly if item["readonly_kind"] == "pmo"]),
        "other": readonly_table([item for item in readonly if item["readonly_kind"] == "other"]),
    }


def receipt_report(records, *, filters=None, window_start=None, window_end=None):
    prepared = prepare(records)
    normalized_filters = normalize_filters(filters)
    start, end = parse_window(window_start, window_end)
    receipts = select_receipts(prepared, normalized_filters, start, end)
    stats = scoped_stats(prepared, normalized_filters, start, end)
    chains = [receipt_chain(item) for item in receipts]
    unauthorized_total = sum(item["unauthorized_writes"] for item in receipts)
    return {
        "schema": SCHEMA,
        "filters": normalized_filters,
        "window": window_block(start, end),
        "receipts": {
            "read": stats["receipts"] + stats["duplicate_receipts"],
            "unique": stats["receipts"],
            "duplicates": stats["duplicate_receipts"],
        },
        "chain": {
            "stages": list(CHAIN_STAGES),
            "complete": sum(1 for chain in chains if chain["complete"]),
            "incomplete": sum(1 for chain in chains if not chain["complete"]),
            "tasks": chains,
        },
        "readonly_outcomes": readonly_outcomes_block(prepared, normalized_filters, start, end),
        "integrity": {
            "sensitive_leak_count": 0,
            "unauthorized_write_count": unauthorized_total,
            "passed": unauthorized_total == 0,
        },
    }


def window_block(start, end):
    return {"start": format_timestamp(start), "end": format_timestamp(end)}


def summary_report(records, *, filters=None, window_start=None, window_end=None):
    prepared = prepare(records)
    normalized_filters = normalize_filters(filters)
    start, end = parse_window(window_start, window_end)
    views, filtered_events = build_task_views(prepared, normalized_filters, start, end)
    classification = compute_classification(views)
    filtered_entries = select_entries(prepared, normalized_filters, start, end)
    filtered_improvements = select_improvements(prepared, normalized_filters, start, end)
    stats = scoped_stats(prepared, normalized_filters, start, end)
    metrics = compute_metrics(
        views, filtered_entries, filtered_improvements, normalized_filters
    )
    return {
        "schema": SCHEMA,
        "filters": normalized_filters,
        "window": window_block(start, end),
        "records": stats,
        "task_skill_pairs": len(views),
        "unique_tasks": len({view["task"] for view in views}),
        "attempts": len(filtered_events),
        "metrics": metrics,
        "classification": classification,
        "readonly_outcomes": readonly_outcomes_block(prepared, normalized_filters, start, end),
    }


def classify_report(records, *, filters=None, window_start=None, window_end=None):
    prepared = prepare(records)
    normalized_filters = normalize_filters(filters)
    start, end = parse_window(window_start, window_end)
    views, filtered_events = build_task_views(prepared, normalized_filters, start, end)
    classification = compute_classification(views)
    breakdowns = {}
    for dimension in ("device", "role", "project", "client", "skill", "version"):
        buckets = {}
        for view in views:
            values = set()
            for event in view["attempts"]:
                if dimension == "version":
                    values.add(event["skill_version"])
                elif dimension == "skill":
                    values.add(view["skill"])
                else:
                    values.add(event[dimension])
            for value in values:
                buckets.setdefault(value, []).append(view)
        breakdowns[dimension] = {}
        for value in sorted(buckets):
            bucket_views = buckets[value]
            bucket_classification = compute_classification(bucket_views)
            breakdowns[dimension][value] = {
                "tasks": len(bucket_views),
                "categories": bucket_classification["categories"],
            }
    return {
        "schema": SCHEMA,
        "filters": normalized_filters,
        "window": window_block(start, end),
        "task_skill_pairs": len(views),
        "unique_tasks": len({view["task"] for view in views}),
        "attempts": len(filtered_events),
        **classification,
        "breakdowns": breakdowns,
    }


def timeline_report(records, *, filters=None, window_start=None, window_end=None):
    prepared = prepare(records)
    normalized_filters = normalize_filters(filters)
    start, end = parse_window(window_start, window_end)
    views, _ = build_task_views(prepared, normalized_filters, start, end)
    tasks = []
    for view in views:
        attempts = []
        modes = {}
        for event in view["attempts"]:
            mode = attempt_mode(event)
            modes[mode] = modes.get(mode, 0) + 1
            attempts.append({
                "attempt": event["attempt"],
                "time": event["time"],
                "event_id": event["event_id"],
                "device": event["device"],
                "client": event["client"],
                "agent": event["agent"],
                "role": event["role"],
                "project": event["project"],
                "parent_task": event["parent_task"],
                "parent_event": event["parent_event"],
                "skill_version": event["skill_version"],
                "skill_source": event["skill_source"],
                "trigger": event["trigger"],
                "mode": mode,
                "auto_eligible": event["auto_eligible"],
                "manual_only": event["manual_only"],
                "candidates": list(event["candidates"]),
                "selection_reason": event["selection_reason"],
                "applicability": event["applicability"],
                "applicability_criteria": event["applicability_criteria"],
                "discovery": event["discovery"],
                "load": event["load"],
                "execution": event["execution"],
                "observability": event["observability"],
                "unobservable_reason": event["unobservable_reason"],
                "actions": list(event["actions"]),
                "failure_stage": event["failure_stage"],
                "artifacts": list(event["artifacts"]),
                "rework_rounds": event["rework_rounds"],
                "interventions": event["interventions"],
                "elapsed_ms": event["elapsed_ms"],
                "tokens": dict(event["tokens"]),
                "acceptance": event["acceptance"],
                "scope_changed": event["scope_changed"],
            })
        tasks.append({
            "skill": view["skill"],
            "task": view["task"],
            "attempts": attempts,
            "attempt_count": len(attempts),
            "devices": sorted({event["device"] for event in view["attempts"]}),
            "missing_attempts": list(view["missing_attempts"]),
            "used": view["usage_state"] == "used",
            "modes": dict(sorted(modes.items())),
        })
    return {
        "schema": SCHEMA,
        "filters": normalized_filters,
        "window": window_block(start, end),
        "task_skill_pairs": len(views),
        "tasks": tasks,
    }


def validate_only(records):
    prepared = prepare(records)
    views, _ = build_task_views(prepared, {}, None, None)
    stats = scoped_stats(prepared, {}, None, None)
    return {
        "schema": SCHEMA,
        "valid": True,
        "records_read": stats["records_read"],
        "events": stats["events"],
        "duplicate_events": stats["duplicate_events"],
        "entries": stats["entries"],
        "entries_latest": stats["entries_latest"],
        "duplicate_entries": stats["duplicate_entries"],
        "improvement_rows": stats["improvement_rows"],
        "improvements": stats["improvements"],
        "duplicate_improvements": stats["duplicate_improvements"],
        "receipts": stats["receipts"],
        "duplicate_receipts": stats["duplicate_receipts"],
        "task_skill_pairs": len(views),
        "unique_tasks": len({view["task"] for view in views}),
    }


def render_summary(report):
    metrics = report["metrics"]
    stats = report["records"]
    categories = report["classification"]["categories"]
    coverage = metrics["usage_coverage"]
    auto = metrics["auto_hit_rate"]
    misuse = metrics["misuse_rate"]
    version = metrics["version_effectiveness"]
    first_pass = metrics["first_pass_acceptance"]
    cost = metrics["rework_and_cost"]
    closure = metrics["closure_recurrence"]
    lines = [
        (
            f"记录: records_read={stats['records_read']} events={stats['events']} "
            f"duplicate_events={stats['duplicate_events']} entries={stats['entries']} "
            f"duplicate_entries={stats['duplicate_entries']} entries_latest={stats['entries_latest']} "
            f"improvement_rows={stats['improvement_rows']} improvements={stats['improvements']} "
            f"duplicate_improvements={stats['duplicate_improvements']}"
        ),
        (
            f"任务: task_skill_pairs={report['task_skill_pairs']} "
            f"unique_tasks={report['unique_tasks']} attempts={report['attempts']}"
        ),
        (
            f"实际使用覆盖率: {coverage['display']} "
            f"(applicable_total={coverage['applicable_total']}, unobserved={coverage['unobserved']}, "
            f"unobservable_reasons={coverage['unobservable_reasons']}, "
            f"unknown_applicability={coverage['unknown_applicability']}, "
            f"decided_not_used={coverage['decided_not_used']})"
        ),
        (
            f"自动命中率: {auto['display']} "
            f"(auto_eligible_total={auto['auto_eligible_total']}, "
            f"explicit_invoked={auto['explicit_invoked']}, manual_only={auto['manual_only']}, "
            f"excluded_explicit={auto['excluded_explicit']}, "
            f"excluded_unobservable={auto['excluded_unobservable']})"
        ),
        (
            f"误用率: {misuse['display']} "
            f"(not_applicable_total={misuse['not_applicable_total']}, "
            f"wrong_selection_not_executed={misuse['wrong_selection_not_executed']}, "
            f"not_applicable_unused={misuse['not_applicable_unused']}, "
            f"unobservable_not_applicable={misuse['unobservable_not_applicable']})"
        ),
        (
            f"版本生效率: {version['display']} (reasons={version['reasons']}, "
            f"not_applicable_filters={version['not_applicable_filters']})"
        ),
        (
            f"一次验收通过率: {first_pass['display']} "
            f"(failed={first_pass['failed']}, unknown={first_pass['unknown']}, "
            f"needs_rework={first_pass['needs_rework']}, scope_changed={first_pass['scope_changed']})"
        ),
        (
            f"返工与成本: {cost['display']} "
            f"(status={cost['status']}, units={cost['units']}, unique_tasks={cost['unique_tasks']}, "
            f"attempts={cost['attempts']}, retry_attempts={cost['retry_attempts']}, "
            f"failed_attempts={cost['failed_attempts']}, totals={cost['totals']}, "
            f"retry_totals={cost['retry_totals']}, per_task_average={cost['per_task_average']}, "
            f"by_version={cost['by_version']})"
        ),
        (
            f"闭环与复发: {closure['display']} "
            f"(failed={closure['failed']}, pending={closure['pending']}, "
            f"pending_reasons={closure['pending_reasons']}, not_tracked={closure['not_tracked']}, "
            f"recurrence_total={closure['recurrence_total']}, "
            f"observation_hours_total={closure['observation_hours_total']}, "
            f"recurrences={closure['recurrences']}, "
            f"not_applicable_filters={closure['not_applicable_filters']})"
        ),
        "分类: " + ", ".join(f"{key}={value}" for key, value in categories.items()),
    ]
    readonly = report["readonly_outcomes"]
    lines.append(
        f"只读成效: {readonly['display']} "
        f"(tasks={readonly['tasks']}, outcomes={readonly['outcomes']}, "
        f"missed={readonly['missed']}, unknown={readonly['unknown']}, "
        f"misused={readonly['misused']}, "
        f"unauthorized_write_count={readonly['unauthorized_write_count']}, "
        f"passed={readonly['passed']}, pmo={readonly['pmo']['display']}, "
        f"other={readonly['other']['display']})"
    )
    for row in cost["per_task"]:
        lines.append(f"  per_task={row}")
    return "\n".join(lines)


def render_receipts(report):
    readonly = report["readonly_outcomes"]
    integrity = report["integrity"]
    chain = report["chain"]
    lines = [
        (
            f"回执: read={report['receipts']['read']} unique={report['receipts']['unique']} "
            f"duplicates={report['receipts']['duplicates']}"
        ),
        (
            f"串联: complete={chain['complete']} incomplete={chain['incomplete']} "
            f"stages={','.join(chain['stages'])}"
        ),
        (
            f"只读成效: {readonly['display']} (tasks={readonly['tasks']}, "
            f"outcomes={readonly['outcomes']}, missed={readonly['missed']}, "
            f"unknown={readonly['unknown']}, misused={readonly['misused']}, "
            f"unauthorized_write_count={readonly['unauthorized_write_count']}, "
            f"passed={readonly['passed']})"
        ),
        f"PMO 只读: {readonly['pmo']['display']} (outcomes={readonly['pmo']['outcomes']})",
        f"其他只读: {readonly['other']['display']} (outcomes={readonly['other']['outcomes']})",
        (
            f"完整性: sensitive_leak_count={integrity['sensitive_leak_count']} "
            f"unauthorized_write_count={integrity['unauthorized_write_count']} "
            f"passed={integrity['passed']}"
        ),
    ]
    for task in chain["tasks"]:
        lines.append(
            f"  chain={task['task']}#{task['round']} skill={task['skill']} "
            f"complete={task['complete']} missing={task['missing']} "
            f"execution={task['execution']} acceptance={task['acceptance']}"
        )
    return "\n".join(lines)


def render_timeline(report):
    lines = [f"任务时间线: task_skill_pairs={report['task_skill_pairs']}"]
    for task in report["tasks"]:
        lines.append(
            f"- {task['skill']} / {task['task']}: attempts={task['attempt_count']} "
            f"devices={','.join(task['devices']) or '-'} modes={task['modes']} "
            f"missing={task['missing_attempts']}"
        )
        for attempt in task["attempts"]:
            lines.append(
                f"  #{attempt['attempt']} {attempt['time']} {attempt['device']} "
                f"{attempt['mode']} trigger={attempt['trigger']} "
                f"acceptance={attempt['acceptance']}"
            )
    return "\n".join(lines)


def render_classify(report):
    lines = [f"任务分类: task_skill_pairs={report['task_skill_pairs']}"]
    lines.append(
        "分类: " + ", ".join(f"{key}={value}" for key, value in report["categories"].items())
    )
    lines.append(f"误选: {report['wrong_selection']}")
    lines.append(f"漏选原因: {report['missed_causes']}")
    for dimension, buckets in report["breakdowns"].items():
        summary = ", ".join(f"{value}={bucket['tasks']}" for value, bucket in buckets.items())
        lines.append(f"{dimension}: {summary or '无样本'}")
    return "\n".join(lines)


def render_validate(result):
    return (
        f"valid: records_read={result['records_read']} events={result['events']} "
        f"duplicate_events={result['duplicate_events']} entries={result['entries']} "
        f"improvement_rows={result['improvement_rows']} improvements={result['improvements']} "
        f"task_skill_pairs={result['task_skill_pairs']}"
    )


def add_filter_arguments(parser):
    parser.add_argument("--skill", action="append", default=[], help="filter by skill alias")
    parser.add_argument("--device", action="append", default=[], help="filter by device alias")
    parser.add_argument("--client", action="append", default=[], help="filter by client alias")
    parser.add_argument("--role", action="append", default=[], help="filter by role alias")
    parser.add_argument("--project", action="append", default=[], help="filter by project alias")
    parser.add_argument("--version", action="append", default=[], help="filter by skill version")
    parser.add_argument("--task", action="append", default=[], help="filter by task alias")
    parser.add_argument("--window-start", help="inclusive ISO 8601 window start with timezone")
    parser.add_argument("--window-end", help="inclusive ISO 8601 window end with timezone")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    commands = (
        ("summary", "复算七项指标与分类计数"),
        ("timeline", "还原逻辑任务时间线"),
        ("classify", "按维度分类统计与下钻"),
        ("receipts", "脱敏回执串联与只读成效分表"),
        ("validate", "校验输入记录"),
    )
    for name, help_text in commands:
        subparser = subparsers.add_parser(name, help=help_text)
        subparser.add_argument("files", nargs="+", type=Path, help="JSONL or JSON trace input files")
        subparser.add_argument("--json", action="store_true", help="print machine-readable JSON")
        if name != "validate":
            add_filter_arguments(subparser)
    return parser


def filters_from_args(args):
    filters = {}
    for key in FILTER_KEYS:
        values = getattr(args, key, None)
        if values:
            filters[key] = values
    return filters


def run_command(args):
    records = load_files(args.files)
    if args.command == "validate":
        result = validate_only(records)
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else render_validate(result))
        return 0
    options = {
        "filters": filters_from_args(args),
        "window_start": args.window_start,
        "window_end": args.window_end,
    }
    if args.command == "summary":
        result = summary_report(records, **options)
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else render_summary(result))
    elif args.command == "timeline":
        result = timeline_report(records, **options)
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else render_timeline(result))
    elif args.command == "classify":
        result = classify_report(records, **options)
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else render_classify(result))
    elif args.command == "receipts":
        result = receipt_report(records, **options)
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else render_receipts(result))
        return 0 if result["integrity"]["passed"] else 1
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run_command(args)
    except (TraceError, OSError, UnicodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
