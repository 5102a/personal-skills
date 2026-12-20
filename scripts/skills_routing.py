#!/usr/bin/env python3
"""Offline routing snapshot, blind scoring, LOOP-01 localization and regression ledger.

The tool is self-contained and deterministic. It reads only explicit local paths,
uses synthetic schemas, never touches the network or real client installations,
and prints UTF-8 output on every platform.
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 1
KINDS = ("positive", "neighbor", "boundary")
KIND_LABELS = {"正例": "positive", "近邻反例": "neighbor", "边界例": "boundary"}
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
EXIT_OK = 0
EXIT_FAIL = 1
EXIT_INPUT = 2
POSITIVE_MIN_PERCENT = 95
NEIGHBOR_MAX_PERCENT = 2
DEFAULT_MIN_CASES = 63

CATEGORY_DISPATCH = "分发"
CATEGORY_SELECTION = "选用"
CATEGORY_LOAD = "加载"
CATEGORY_EXECUTION = "执行"
CATEGORY_CONTENT = "内容"
CATEGORY_ENVIRONMENT = "环境"
CATEGORY_UNKNOWN = "unknown"
CATEGORIES = (
    CATEGORY_DISPATCH,
    CATEGORY_LOAD,
    CATEGORY_SELECTION,
    CATEGORY_ENVIRONMENT,
    CATEGORY_CONTENT,
    CATEGORY_EXECUTION,
)
CATEGORY_IDS = {
    CATEGORY_DISPATCH: "dispatch",
    CATEGORY_SELECTION: "selection",
    CATEGORY_LOAD: "load",
    CATEGORY_EXECUTION: "execution",
    CATEGORY_CONTENT: "content",
    CATEGORY_ENVIRONMENT: "environment",
    CATEGORY_UNKNOWN: "unknown",
}
RECOMMENDATIONS = {
    CATEGORY_DISPATCH: "在目标角色或客户端补齐分发范围后重新验证；无需修改正文。",
    CATEGORY_LOAD: "刷新会话或重新加载已更新版本后复验；无需修改正文。",
    CATEGORY_SELECTION: "复核 description 与触发边界并用固定题包盲评定位；先不改正文。",
    CATEGORY_EXECUTION: "复核执行记录与步骤顺序；正文步骤齐全，不因执行失败直接改正文。",
    CATEGORY_CONTENT: "正文确实缺少必要步骤，仅补充缺失步骤并加入回归题包。",
    CATEGORY_ENVIRONMENT: "恢复外部工具可用性后复验；不建议修改正文。",
    CATEGORY_UNKNOWN: "补充观测证据后再定位；不提出正文修订。",
}
CONFIDENCE_BOUNDARIES = {
    CATEGORY_DISPATCH: [
        "仅依据提供的分发观测与证据，未读取真实客户端配置。",
        "未验证目标客户端是否已安装同名入口或存在旧名冲突。",
    ],
    CATEGORY_LOAD: [
        "仅依据提供的版本字段，未执行真实加载或缓存检查。",
        "无法区分客户端缓存与已有会话未刷新两种机制。",
    ],
    CATEGORY_SELECTION: [
        "仅依据选择结果，未验证模型内部决策原因。",
        "不区分 description 歧义、上下文缺失或候选集合噪声，需盲评题包复验。",
    ],
    CATEGORY_ENVIRONMENT: [
        "仅依据外部工具可用性观测，未尝试安装或修复工具。",
        "工具不可用可能掩盖后续内容或执行问题，恢复后需复验。",
    ],
    CATEGORY_CONTENT: [
        "仅对明确缺失的步骤建议正文修订，未评审其余步骤正确性。",
        "需要回归题包与独立复核确认修订没有吞掉既有正例。",
    ],
    CATEGORY_EXECUTION: [
        "仅依据执行失败观测，未核对全量操作日志。",
        "仅在选中、加载、正文步骤与环境均明确无缺口时归类为执行问题。",
    ],
    CATEGORY_UNKNOWN: [
        "证据不足或观测冲突时不臆断分类。",
        "需要补充观测字段与可复现证据后重新定位。",
    ],
}
SESSION_OBSERVATION_TYPES = {
    "assigned": "bool_or_none",
    "expected_version": "str_or_none",
    "loaded_version": "str_or_none",
    "expected_skill": "str_or_none",
    "selected_skill": "str_or_none",
    "candidate_skills": "list_or_none",
    "body_has_required_step": "bool_or_none",
    "missing_steps": "list_or_none",
    "external_tool_available": "bool_or_none",
    "external_tool": "str_or_none",
    "execution_failed": "bool_or_none",
    "execution_detail": "str_or_none",
}
SENSITIVE_PATTERNS = (
    re.compile(r"\bSECRET[_-][A-Z0-9_]{3,}\b"),
    re.compile(r"\bTOKEN[_-][A-Z0-9_]{3,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
)
MANIFEST_KEYS = (
    "schema",
    "source",
    "cases_sha256",
    "catalog_sha256",
    "fingerprint",
    "total",
    "skill_count",
    "distribution",
    "skills",
)


class InputError(Exception):
    """Raised when input validation fails (documented exit code 2)."""


class EvaluationError(Exception):
    """Raised when a well-formed deck fails a closed acceptance rule (exit code 1)."""

    def __init__(self, failures):
        super().__init__(", ".join(failures))
        self.failures = list(failures)


def write_text(stream, text):
    """Write UTF-8 without newline translation, even when the console code page differs."""
    data = text.encode("utf-8")
    flush = getattr(stream, "flush", None)
    if flush is not None:
        try:
            flush()
        except (OSError, ValueError):
            pass
    buffer = getattr(stream, "buffer", None)
    if buffer is not None:
        buffer.write(data)
        buffer.flush()
    else:
        stream.write(text)
        stream.flush()


def dump_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def emit_json(value):
    write_text(sys.stdout, dump_json(value))


def emit_error(message, json_mode=False):
    text, _ = redact_text(message)
    if json_mode:
        payload = json.dumps({"code": "input_error", "message": text},
                             ensure_ascii=False, sort_keys=True)
        write_text(sys.stderr, f"error: {payload}\n")
    else:
        write_text(sys.stderr, f"error: {text}\n")


def read_json_file(path, label):
    target = Path(path)
    if not target.is_file():
        raise InputError(f"{label} file not found: {target.name}")
    try:
        text = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise InputError(f"cannot read {label} file: {target.name}") from exc
    except UnicodeDecodeError as exc:
        raise InputError(f"{label} file is not valid UTF-8: {target.name}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise InputError(
            f"{label} is not valid JSON: line {exc.lineno} column {exc.colno}"
        ) from exc


def write_json_file(path, value):
    target = Path(path)
    if target.exists() and target.is_dir():
        raise InputError(f"output path is a directory: {target.name}")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise InputError(f"cannot create output directory for: {target.name}") from exc
    text = dump_json(value)
    temp_name = None
    try:
        handle, temp_name = tempfile.mkstemp(prefix=".skills-routing-", dir=str(target.parent))
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as output:
            output.write(text)
        os.replace(temp_name, target)
        temp_name = None
    except OSError as exc:
        raise InputError(f"cannot write output file: {target.name}") from exc
    finally:
        if temp_name is not None:
            try:
                os.unlink(temp_name)
            except OSError:
                pass


def redact_text(text):
    if not isinstance(text, str):
        return text, 0
    total = 0
    result = text
    for pattern in SENSITIVE_PATTERNS:
        result, count = pattern.subn("[REDACTED]", result)
        total += count
    return result, total


def redact_structure(value):
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        items = []
        total = 0
        for item in value:
            redacted, count = redact_structure(item)
            items.append(redacted)
            total += count
        return items, total
    if isinstance(value, dict):
        mapping = {}
        total = 0
        for key, item in value.items():
            new_key = key
            if isinstance(key, str):
                redacted_key, key_count = redact_text(key)
                new_key = redacted_key
                total += key_count
            redacted, count = redact_structure(item)
            mapping[new_key] = redacted
            total += count
        return mapping, total
    return value, 0


def parse_skill_file(path):
    skill_ref = f"skills/{path.parent.parent.name}/{path.parent.name}/SKILL.md"
    try:
        text = Path(path).read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise InputError(f"skill file is not valid UTF-8: {skill_ref}") from exc
    except OSError as exc:
        raise InputError(f"cannot read skill file: {skill_ref}") from exc
    match = re.match(r"\A---[ \t]*\n(.*?)^---[ \t]*$", text, re.M | re.S)
    if not match:
        raise InputError(f"missing frontmatter in {skill_ref}")
    meta = {}
    for line in match.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            continue
        key, _, raw_value = line.partition(":")
        key = key.strip()
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            if value[0] == "\"":
                try:
                    value = json.loads(value)
                except json.JSONDecodeError:
                    value = value[1:-1]
            else:
                value = value[1:-1]
        meta[key] = value
    name = meta.get("name")
    description = meta.get("description")
    if not isinstance(name, str) or not name:
        raise InputError("skill frontmatter is missing name")
    if not isinstance(description, str) or not description:
        raise InputError(f"skill {name} frontmatter is missing description")
    explicit_raw = meta.get("disable-model-invocation", "false")
    if isinstance(explicit_raw, bool):
        explicit = explicit_raw
    elif isinstance(explicit_raw, str) and explicit_raw.lower() in ("true", "false"):
        explicit = explicit_raw.lower() == "true"
    else:
        raise InputError(f"skill {name} disable-model-invocation must be boolean")
    return {"name": name, "description": description, "explicit_only": explicit}


def load_catalog(catalog_root):
    root = Path(catalog_root)
    if not root.is_dir():
        raise InputError("catalog root is not a directory")
    files = sorted((root / "skills").glob("*/*/SKILL.md"))
    if not files:
        raise InputError("no skills found in catalog")
    skills = []
    seen = set()
    for path in files:
        meta = parse_skill_file(path)
        name = meta["name"]
        if name != path.parent.name:
            raise InputError(
                f"skill name {name} does not match directory {path.parent.name}"
            )
        if name in seen:
            raise InputError(f"duplicate skill name in catalog: {name}")
        seen.add(name)
        skills.append(meta)
    skills.sort(key=lambda item: item["name"])
    return skills


def read_cases(text, skill_names):
    section = None
    cases = []
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
        if not line.startswith("| "):
            continue
        cells = [part.strip() for part in line.strip("|").split("|")]
        if section in skill_names and len(cells) == 3:
            tokens = cells[0].split()
            label = tokens[-1] if tokens else ""
            if label in KIND_LABELS:
                kind = KIND_LABELS[label]
                request, criteria = cells[1].strip(), cells[2].strip()
                if not request or not criteria:
                    raise InputError(f"empty request or criteria in section {section}")
                cases.append({
                    "skill": section,
                    "kind": kind,
                    "request": request,
                    "criteria": criteria,
                })
        elif len(cells) == 4 and cells[0].startswith("`"):
            name = cells[0].strip("`")
            if name not in skill_names:
                raise InputError(f"cases reference unknown skill: {name}")
            for kind, cell in zip(KINDS, cells[1:], strict=True):
                if " → " not in cell:
                    raise InputError(f"case row for {name} is missing request arrow")
                request, criteria = cell.split(" → ", 1)
                request, criteria = request.strip(), criteria.strip()
                if not request or not criteria:
                    raise InputError(f"case row for {name} has empty request or criteria")
                cases.append({
                    "skill": name,
                    "kind": kind,
                    "request": request,
                    "criteria": criteria,
                })
    return cases


def build_deck(catalog_root, cases_path, min_cases=0):
    if type(min_cases) is not int or min_cases < 0:
        raise InputError("min_cases must be a non-negative integer")
    cases_file = Path(cases_path)
    if not cases_file.is_file():
        raise InputError(f"cases file not found: {cases_file.name}")
    try:
        cases_bytes = cases_file.read_bytes()
        normalized_cases_bytes = cases_bytes.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        cases_text = cases_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InputError(f"cases file is not valid UTF-8: {cases_file.name}") from exc
    except OSError as exc:
        raise InputError(f"cannot read cases file: {cases_file.name}") from exc
    catalog = load_catalog(catalog_root)
    skill_names = {skill["name"] for skill in catalog}
    raw_cases = read_cases(cases_text, skill_names)
    if not raw_cases:
        raise InputError("cases file contains no parseable questions")
    questions = []
    for index, item in enumerate(raw_cases, 1):
        skill = next(entry for entry in catalog if entry["name"] == item["skill"])
        request_sha = hashlib.sha256(item["request"].encode("utf-8")).hexdigest()
        questions.append({
            "id": index,
            "skill": item["skill"],
            "kind": item["kind"],
            "request": item["request"],
            "criteria": item["criteria"],
            "request_sha256": request_sha,
            "explicit_only": skill["explicit_only"],
        })
    total = len(questions)
    if min_cases and total < min_cases:
        raise EvaluationError(["count_below_min"])
    counts = Counter(question["kind"] for question in questions)
    distribution = {kind: counts.get(kind, 0) for kind in KINDS}
    skill_payload = [
        {
            "name": skill["name"],
            "description": skill["description"],
            "explicit_only": skill["explicit_only"],
        }
        for skill in catalog
    ]
    catalog_sha256 = hashlib.sha256(
        json.dumps(skill_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    fingerprint_payload = {
        "skills": skill_payload,
        "questions": [
            {key: question[key] for key in ("id", "skill", "kind", "request", "criteria")}
            for question in questions
        ],
    }
    fingerprint = hashlib.sha256(
        json.dumps(fingerprint_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    deck = {
        "schema": SCHEMA,
        "source": cases_file.name,
        "cases_sha256": hashlib.sha256(normalized_cases_bytes).hexdigest(),
        "catalog_sha256": catalog_sha256,
        "fingerprint": fingerprint,
        "total": total,
        "skill_count": len(catalog),
        "distribution": distribution,
        "skills": [skill["name"] for skill in catalog],
        "catalog": skill_payload,
        "questions": questions,
    }
    return deck


def build_manifest(deck):
    manifest = {key: deck[key] for key in MANIFEST_KEYS}
    redacted, _ = redact_structure(manifest)
    if len(redacted["skills"]) != len(set(redacted["skills"])):
        raise InputError("snapshot manifest skills collide after redaction; refusing to emit a pin")
    return redacted


def validate_manifest(data):
    if not isinstance(data, dict):
        raise InputError("snapshot manifest must be a JSON object")
    unknown = sorted(set(data) - set(MANIFEST_KEYS))
    if unknown:
        raise InputError(f"snapshot manifest has unknown fields: {', '.join(unknown)}")
    missing = [key for key in MANIFEST_KEYS if key not in data]
    if missing:
        raise InputError(f"snapshot manifest is missing fields: {', '.join(missing)}")
    if type(data["schema"]) is not int or data["schema"] != SCHEMA:
        raise InputError("snapshot manifest schema must be 1")
    if not isinstance(data["source"], str) or not data["source"].strip():
        raise InputError("snapshot manifest source must be a non-empty string")
    for key in ("cases_sha256", "catalog_sha256", "fingerprint"):
        value = data[key]
        if not isinstance(value, str) or not SHA256_RE.fullmatch(value):
            raise InputError(f"snapshot manifest {key} must be a SHA-256 hex digest")
    if type(data["total"]) is not int or data["total"] < 0:
        raise InputError("snapshot manifest total must be a non-negative integer")
    if type(data["skill_count"]) is not int or data["skill_count"] < 0:
        raise InputError("snapshot manifest skill_count must be a non-negative integer")
    distribution = data["distribution"]
    if not isinstance(distribution, dict) or set(distribution) != set(KINDS):
        raise InputError("snapshot manifest distribution must map positive/neighbor/boundary")
    for kind in KINDS:
        value = distribution[kind]
        if type(value) is not int or value < 0:
            raise InputError(f"snapshot manifest distribution.{kind} must be a non-negative integer")
    if sum(distribution.values()) != data["total"]:
        raise InputError("snapshot manifest distribution must sum to total")
    skills = data["skills"]
    if (not isinstance(skills, list) or any(not isinstance(item, str) or not item for item in skills)
            or len(skills) != len(set(skills))):
        raise InputError("snapshot manifest skills must be a unique string list")
    if len(skills) != data["skill_count"]:
        raise InputError("snapshot manifest skill_count does not match skills length")
    return {key: data[key] for key in MANIFEST_KEYS}


def check_snapshot(deck, pinned_manifest):
    pinned = validate_manifest(pinned_manifest)
    current = build_manifest(deck)
    reasons = []
    for key in ("source", "fingerprint", "cases_sha256", "catalog_sha256", "total",
                "distribution", "skill_count", "skills"):
        if current[key] != pinned[key]:
            reasons.append(f"{key} changed")
    if current["total"] < pinned["total"]:
        reasons.append(f"count_decreased: pinned={pinned['total']} current={current['total']}")
    report = {
        "schema": SCHEMA,
        "ok": not reasons,
        "drift": bool(reasons),
        "reasons": reasons,
        "current": current,
        "pinned": pinned,
    }
    report, redacted_fields = redact_structure(report)
    report["redaction"] = {"fields": redacted_fields}
    return report


def require_nonempty_str(value, label):
    if not isinstance(value, str) or not value.strip():
        raise InputError(f"{label} must be a non-empty string")
    return value


def require_bool(value, label):
    if type(value) is not bool:
        raise InputError(f"{label} must be a boolean")
    return value


def require_int(value, label):
    if type(value) is not int:
        raise InputError(f"{label} must be an integer")
    return value


def validate_boundary_rules(raw_rules, known_skills):
    if raw_rules is None:
        return {}
    if not isinstance(raw_rules, dict):
        raise InputError("boundary_rules must be a JSON object")
    rules = {}
    for rule_id, rule in raw_rules.items():
        if not isinstance(rule_id, str) or not rule_id.strip():
            raise InputError("boundary rule identifiers must be non-empty strings")
        if not isinstance(rule, dict):
            raise InputError(f"boundary rule {rule_id} must be an object")
        written = rule.get("written")
        if not isinstance(written, str):
            raise InputError(f"boundary rule {rule_id} written must be a string")
        decision = rule.get("decision")
        if decision not in ("target", "none", "other"):
            raise InputError(f"boundary rule {rule_id} decision must be target, none or other")
        normalized = {"written": written, "decision": decision}
        if "expected_skill" in rule:
            expected_skill = rule["expected_skill"]
            if not isinstance(expected_skill, str) or expected_skill not in known_skills:
                raise InputError(f"boundary rule {rule_id} expected_skill must be a known skill")
            normalized["expected_skill"] = expected_skill
        extra = set(rule) - {"written", "decision", "expected_skill"}
        if extra:
            raise InputError(f"boundary rule {rule_id} has unknown fields: {', '.join(sorted(extra))}")
        rules[rule_id] = normalized
    return rules


def validate_record(deck, record):
    if not isinstance(record, dict):
        raise InputError("blind record must be a JSON object")
    if type(record.get("schema")) is not int or record["schema"] != SCHEMA:
        raise InputError("blind record schema must be 1")
    allowed_top = {
        "schema", "snapshot_fingerprint", "blind", "model", "client_version",
        "conclusion", "candidate_skills", "boundary_rules", "records",
    }
    extra_top = set(record) - allowed_top
    if extra_top:
        raise InputError(f"blind record has unknown fields: {', '.join(sorted(extra_top))}")
    fingerprint = record.get("snapshot_fingerprint")
    if not isinstance(fingerprint, str) or not SHA256_RE.fullmatch(fingerprint):
        raise InputError("blind record snapshot_fingerprint must be a SHA-256 hex digest")
    blind = require_bool(record.get("blind"), "blind record blind")
    model = require_nonempty_str(record.get("model"), "blind record model")
    client_version = require_nonempty_str(record.get("client_version"), "blind record client_version")
    conclusion = record.get("conclusion")
    if conclusion is not None:
        conclusion = require_nonempty_str(conclusion, "blind record conclusion")
    known_skills = {skill["name"] for skill in deck["catalog"]}
    candidate_skills = record.get("candidate_skills")
    if not isinstance(candidate_skills, list) or any(
            not isinstance(item, str) or not item for item in candidate_skills):
        raise InputError("candidate_skills must be a list of non-empty skill names")
    if len(candidate_skills) != len(set(candidate_skills)):
        raise InputError("candidate_skills must not contain duplicates")
    unknown_candidates = sorted(set(candidate_skills) - known_skills)
    if unknown_candidates:
        raise InputError(f"candidate_skills names unknown skill: {unknown_candidates[0]}")
    missing_candidates = sorted(known_skills - set(candidate_skills))
    if missing_candidates:
        raise InputError(f"candidate_skills must cover every deck skill; missing {missing_candidates[0]}")
    rules = validate_boundary_rules(record.get("boundary_rules"), known_skills)
    raw_records = record.get("records")
    if not isinstance(raw_records, list):
        raise InputError("blind record records must be a list")
    question_map = {question["id"]: question for question in deck["questions"]}
    allowed_entry = {"question_id", "kind", "target", "choice", "rule", "note"}
    seen = {}
    for position, entry in enumerate(raw_records):
        if not isinstance(entry, dict):
            raise InputError(f"record {position + 1} must be an object")
        extra = set(entry) - allowed_entry
        if extra:
            raise InputError(f"record {position + 1} has unknown fields: {', '.join(sorted(extra))}")
        question_id = require_int(entry.get("question_id"), f"record {position + 1} question_id")
        if question_id not in question_map:
            raise InputError(f"record {position + 1} references unknown question_id {question_id}")
        if question_id in seen:
            raise InputError(f"duplicate record for question_id {question_id}")
        question = question_map[question_id]
        kind = entry.get("kind")
        if kind not in KINDS:
            raise InputError(f"record {position + 1} kind must be positive, neighbor or boundary")
        if kind != question["kind"]:
            raise InputError(f"record for question_id {question_id} kind does not match deck")
        target = entry.get("target")
        if target != question["skill"]:
            raise InputError(f"record for question_id {question_id} target does not match deck")
        choice = entry.get("choice")
        if choice is not None and (not isinstance(choice, str) or choice not in known_skills):
            raise InputError(f"record for question_id {question_id} choice must be null or a known skill")
        rule_id = entry.get("rule")
        if rule_id is not None and not isinstance(rule_id, str):
            raise InputError(f"record for question_id {question_id} rule must be a string")
        note = entry.get("note")
        if note is not None and not isinstance(note, str):
            raise InputError(f"record for question_id {question_id} note must be a string")
        seen[question_id] = entry
    return {
        "fingerprint": fingerprint,
        "blind": blind,
        "model": model,
        "client_version": client_version,
        "conclusion": conclusion,
        "rules": rules,
        "records": seen,
    }


def evaluate_record(deck, record):
    parsed = validate_record(deck, record)
    failures = []
    fingerprint_match = parsed["fingerprint"] == deck["fingerprint"]
    if not fingerprint_match:
        failures.append("snapshot_fingerprint_mismatch")
    if not parsed["blind"]:
        failures.append("unblinded")
    question_map = {question["id"]: question for question in deck["questions"]}
    records = parsed["records"]
    missing_ids = [question["id"] for question in deck["questions"] if question["id"] not in records]
    if missing_ids:
        failures.append("missing_records")
    explicit_names = {
        question["skill"] for question in deck["questions"] if question.get("explicit_only")
    }
    details = []
    positive_total = 0
    positive_hits = 0
    neighbor_total = 0
    false_triggers = 0
    boundary_total = 0
    boundary_consistent = 0
    boundary_inconsistent = 0
    boundary_missing_rules = 0
    forbidden_automatic = 0
    for question in deck["questions"]:
        question_id = question["id"]
        kind = question["kind"]
        target = question["skill"]
        explicit = bool(question.get("explicit_only"))
        detail = {
            "question_id": question_id,
            "kind": kind,
            "target": target,
            "explicit_only": explicit,
            "request_sha256": question.get("request_sha256"),
        }
        entry = records.get(question_id)
        if entry is None:
            detail["choice"] = None
            detail["outcome"] = "missing_record"
            details.append(detail)
            if kind == "positive":
                positive_total += 1
            elif kind == "neighbor":
                neighbor_total += 1
            else:
                boundary_total += 1
            continue
        choice = entry.get("choice")
        detail["choice"] = choice
        if entry.get("note") is not None:
            detail["note"] = entry["note"]
        if choice in explicit_names:
            forbidden_automatic += 1
            detail["forbidden_automatic"] = True
        if kind == "positive":
            positive_total += 1
            expected = None if explicit else target
            detail["expected"] = expected
            if choice == expected:
                positive_hits += 1
                detail["outcome"] = "hit"
            else:
                detail["outcome"] = "miss"
        elif kind == "neighbor":
            neighbor_total += 1
            detail["expected"] = f"not {target}"
            if choice == target:
                false_triggers += 1
                detail["outcome"] = "false_trigger"
            else:
                detail["outcome"] = "avoided"
        else:
            boundary_total += 1
            rule_id = entry.get("rule")
            if isinstance(rule_id, str) and rule_id and rule_id in parsed["rules"]:
                rule = parsed["rules"][rule_id]
                detail["rule"] = rule_id
                if not rule["written"].strip():
                    boundary_missing_rules += 1
                    detail["outcome"] = "missing_rule"
                    detail["reason"] = "written rule is empty"
                else:
                    detail["rule_written"] = rule["written"]
                    observed = "none" if choice is None else ("target" if choice == target else "other")
                    detail["observed_decision"] = observed
                    detail["rule_decision"] = rule["decision"]
                    if observed != rule["decision"]:
                        boundary_inconsistent += 1
                        detail["outcome"] = "inconsistent"
                    elif "expected_skill" in rule and choice != rule["expected_skill"]:
                        boundary_inconsistent += 1
                        detail["outcome"] = "inconsistent"
                    else:
                        boundary_consistent += 1
                        detail["outcome"] = "consistent"
            else:
                boundary_missing_rules += 1
                detail["outcome"] = "missing_rule"
                detail["reason"] = "missing or unknown written rule"
        details.append(detail)
    positive_passed = (
        positive_total > 0 and positive_hits * 100 >= POSITIVE_MIN_PERCENT * positive_total
    )
    neighbor_passed = (
        neighbor_total > 0 and false_triggers * 100 <= NEIGHBOR_MAX_PERCENT * neighbor_total
    )
    boundary_passed = (
        boundary_total > 0
        and boundary_consistent == boundary_total
        and boundary_inconsistent == 0
        and boundary_missing_rules == 0
    )
    if not positive_passed:
        failures.append("positive_below_threshold")
    if not neighbor_passed:
        failures.append("neighbor_above_threshold")
    if boundary_inconsistent > 0:
        failures.append("boundary_inconsistent")
    if boundary_missing_rules > 0:
        failures.append("boundary_rule_missing")
    if not boundary_passed and boundary_inconsistent == 0 and boundary_missing_rules == 0:
        failures.append("boundary_incomplete")
    if forbidden_automatic > 0:
        failures.append("forbidden_automatic_choice")
    report = {
        "schema": SCHEMA,
        "ok": not failures,
        "failures": failures,
        "conclusion": "pass" if not failures else "fail",
        "snapshot_fingerprint": deck["fingerprint"],
        "record_snapshot_fingerprint": parsed["fingerprint"],
        "snapshot_match": fingerprint_match,
        "blind": parsed["blind"],
        "model": parsed["model"],
        "client_version": parsed["client_version"],
        "thresholds": {
            "positive_min_rate": POSITIVE_MIN_PERCENT / 100,
            "neighbor_max_false_trigger_rate": NEIGHBOR_MAX_PERCENT / 100,
            "boundary_rule": "written-consistent",
        },
        "summary": {
            "total_questions": len(deck["questions"]),
            "covered": len(records),
            "missing": len(missing_ids),
            "missing_question_ids": missing_ids,
            "positive": {
                "total": positive_total,
                "hits": positive_hits,
                "rate": positive_hits / positive_total if positive_total else 0.0,
                "passed": positive_passed,
            },
            "neighbor": {
                "total": neighbor_total,
                "false_triggers": false_triggers,
                "rate": false_triggers / neighbor_total if neighbor_total else 0.0,
                "passed": neighbor_passed,
            },
            "boundary": {
                "total": boundary_total,
                "consistent": boundary_consistent,
                "inconsistent": boundary_inconsistent,
                "missing_rules": boundary_missing_rules,
                "passed": boundary_passed,
            },
            "forbidden_automatic": forbidden_automatic,
        },
        "details": details,
    }
    if parsed["conclusion"] is not None:
        report["record_conclusion"] = parsed["conclusion"]
    report, redacted_fields = redact_structure(report)
    report["redaction"] = {"fields": redacted_fields}
    return report


def validate_observation_value(key, value):
    expected = SESSION_OBSERVATION_TYPES[key]
    if value is None:
        return None
    if expected == "bool_or_none":
        if type(value) is not bool:
            raise InputError(f"observations.{key} must be a boolean or null")
        return value
    if expected == "str_or_none":
        if not isinstance(value, str) or not value.strip():
            raise InputError(f"observations.{key} must be a non-empty string or null")
        return value
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise InputError(f"observations.{key} must be a list of non-empty strings or null")
    return list(value)


def validate_sample(sample, seen_ids):
    if not isinstance(sample, dict):
        raise InputError("fault sample must be a JSON object")
    allowed = {"id", "title", "observations", "evidence", "repro"}
    extra = set(sample) - allowed
    if extra:
        raise InputError(f"fault sample has unknown fields: {', '.join(sorted(extra))}")
    sample_id = require_nonempty_str(sample.get("id"), "fault sample id")
    if sample_id in seen_ids:
        raise InputError(f"duplicate fault sample id: {sample_id}")
    seen_ids.add(sample_id)
    if "title" in sample:
        require_nonempty_str(sample["title"], f"sample {sample_id} title")
    observations = sample.get("observations")
    if not isinstance(observations, dict):
        raise InputError(f"sample {sample_id} observations must be an object")
    unknown_keys = sorted(set(observations) - set(SESSION_OBSERVATION_TYPES))
    if unknown_keys:
        raise InputError(f"sample {sample_id} has unknown observations: {', '.join(unknown_keys)}")
    normalized_obs = {}
    for key, value in observations.items():
        normalized_obs[key] = validate_observation_value(key, value)
    evidence = sample.get("evidence")
    if not isinstance(evidence, list) or any(not isinstance(item, str) for item in evidence):
        raise InputError(f"sample {sample_id} evidence must be a list of strings")
    evidence = [item.strip() for item in evidence if item.strip()]
    repro = sample.get("repro")
    if repro is not None:
        require_nonempty_str(repro, f"sample {sample_id} repro")
    return {
        "id": sample_id,
        "title": sample.get("title"),
        "observations": normalized_obs,
        "evidence": evidence,
        "repro": repro,
    }


def build_repro(sample):
    if sample["repro"]:
        return sample["repro"]
    obs_text = json.dumps(sample["observations"], ensure_ascii=False, sort_keys=True)
    return f"synthetic replay: id={sample['id']}; observations={obs_text}"


def unknown_result(sample, basis, reason):
    return {
        "id": sample["id"],
        "category": CATEGORY_UNKNOWN,
        "category_id": CATEGORY_IDS[CATEGORY_UNKNOWN],
        "confidence": "unknown",
        "basis": basis,
        "confidence_boundaries": list(CONFIDENCE_BOUNDARIES[CATEGORY_UNKNOWN]),
        "repro": build_repro(sample),
        "root_cause_key": None,
        "suggest_body_revision": False,
        "recommendation": RECOMMENDATIONS[CATEGORY_UNKNOWN],
        "unknown_reason": reason,
    }


def classify_sample(sample):
    obs = sample["observations"]
    evidence = sample["evidence"]
    evidence_basis = [f"evidence: {item}" for item in evidence]
    if not evidence:
        return unknown_result(
            sample,
            ["no evidence supplied with the fault sample"],
            "evidence_missing",
        )
    if obs.get("body_has_required_step") is True and obs.get("missing_steps"):
        return unknown_result(
            sample,
            [
                "observations.body_has_required_step=true conflicts with non-empty observations.missing_steps",
                *evidence_basis,
            ],
            "conflicting_body_evidence",
        )
    matches = []

    def add_match(category, note, key, observation_text):
        matches.append({
            "category": category,
            "note": note,
            "key": key,
            "observation": observation_text,
        })

    expected_skill = obs.get("expected_skill")
    selected_skill = obs.get("selected_skill")
    candidates = obs.get("candidate_skills")
    assigned = obs.get("assigned")
    expected_version = obs.get("expected_version")
    loaded_version = obs.get("loaded_version")
    missing_steps = [item for item in (obs.get("missing_steps") or []) if item.strip()]
    if assigned is False:
        add_match(
            CATEGORY_DISPATCH,
            "技能未分配到目标角色或范围",
            f"分发:skill={expected_skill or 'unknown'}",
            "observations.assigned=false",
        )
    if (assigned is not False and isinstance(candidates, list) and expected_skill
            and expected_skill not in candidates):
        add_match(
            CATEGORY_DISPATCH,
            "目标技能未进入候选分发范围",
            f"分发:skill={expected_skill}:not-in-candidates",
            "observations.expected_skill missing from observations.candidate_skills",
        )
    if assigned is not False and expected_version is not None:
        if "loaded_version" in obs and loaded_version is not None and loaded_version != expected_version:
            add_match(
                CATEGORY_LOAD,
                "旧版未刷新（加载版本与期望版本不一致）",
                f"加载:skill={expected_skill or selected_skill or 'unknown'}"
                f":expected={expected_version}:loaded={loaded_version}",
                f"observations.loaded_version={loaded_version} != observations.expected_version={expected_version}",
            )
        elif assigned is True and "loaded_version" in obs and loaded_version is None:
            add_match(
                CATEGORY_LOAD,
                "技能已分发但当前会话尚未加载",
                f"加载:skill={expected_skill or selected_skill or 'unknown'}"
                f":expected={expected_version}:loaded=null",
                "observations.loaded_version=null while observations.assigned=true",
            )
    if (expected_skill and "selected_skill" in obs and selected_skill != expected_skill
            and not (isinstance(candidates, list) and expected_skill not in candidates)):
        add_match(
            CATEGORY_SELECTION,
            "选路错误（选择与目标技能不一致）",
            f"选用:expected={expected_skill}:selected={selected_skill}",
            f"observations.selected_skill={selected_skill} != observations.expected_skill={expected_skill}",
        )
    if obs.get("external_tool_available") is False:
        add_match(
            CATEGORY_ENVIRONMENT,
            "外部工具不可用",
            f"环境:tool={obs.get('external_tool') or 'unspecified'}",
            "observations.external_tool_available=false",
        )
    if obs.get("body_has_required_step") is False or missing_steps:
        steps_label = ",".join(sorted(missing_steps)) if missing_steps else "required-step"
        add_match(
            CATEGORY_CONTENT,
            "技能正文缺少必要步骤",
            f"内容:skill={expected_skill or selected_skill or 'unknown'}:steps={steps_label}",
            "observations.body_has_required_step=false"
            if obs.get("body_has_required_step") is False
            else "observations.missing_steps is non-empty",
        )
    if obs.get("execution_failed") is True:
        add_match(
            CATEGORY_EXECUTION,
            "执行失败（选中、加载、正文步骤与环境均无明显缺口）",
            f"执行:skill={selected_skill or expected_skill or 'unknown'}"
            f":detail={obs.get('execution_detail') or 'unspecified'}",
            "observations.execution_failed=true",
        )
    if not matches:
        return unknown_result(
            sample,
            [
                "observations do not match any of the six LOOP-01 root causes",
                *evidence_basis,
            ],
            "no_decisive_observation",
        )
    primary = matches[0]
    basis = [f"{primary['observation']}: {primary['note']}", *evidence_basis]
    for extra in matches[1:]:
        basis.append(f"also observed {extra['observation']}: {extra['note']}")
    boundaries = list(CONFIDENCE_BOUNDARIES[primary["category"]])
    if len(matches) > 1:
        confidence = "medium"
        other_categories = []
        for extra in matches[1:]:
            if extra["category"] not in other_categories:
                other_categories.append(extra["category"])
        basis.append(
            "multiple candidate causes observed: " + ", ".join(other_categories)
        )
        boundaries.append(
            "存在多个候选根因（" + ", ".join(other_categories) + "）；按优先级取主因，需逐项隔离复验。"
        )
    else:
        confidence = "high"
    result = {
        "id": sample["id"],
        "category": primary["category"],
        "category_id": CATEGORY_IDS[primary["category"]],
        "confidence": confidence,
        "basis": basis,
        "confidence_boundaries": boundaries,
        "repro": build_repro(sample),
        "root_cause_key": primary["key"],
        "suggest_body_revision": primary["category"] == CATEGORY_CONTENT,
        "recommendation": RECOMMENDATIONS[primary["category"]],
    }
    if len(matches) > 1:
        result["competing_categories"] = [
            item["category"] for item in matches[1:] if item["category"] != primary["category"]
        ]
    return result


def locate_samples(samples):
    if not isinstance(samples, list):
        raise InputError("samples must be a list")
    seen_ids = set()
    normalized = [validate_sample(sample, seen_ids) for sample in samples]
    results = []
    tracking = {}
    unknown_samples = []
    for sample in normalized:
        result = classify_sample(sample)
        results.append(result)
        if result["category"] == CATEGORY_UNKNOWN:
            unknown_samples.append(result["id"])
            continue
        key = result["root_cause_key"]
        if key not in tracking:
            tracking[key] = {
                "root_cause_key": key,
                "category": result["category"],
                "category_id": result["category_id"],
                "sample_ids": [],
                "occurrences": 0,
                "suggest_body_revision": result["suggest_body_revision"],
                "recommendation": result["recommendation"],
                "repro_example": result["repro"],
            }
        tracking[key]["sample_ids"].append(result["id"])
        tracking[key]["occurrences"] += 1
    tracking_items = list(tracking.values())
    counts = Counter(result["category"] for result in results)
    by_category = {category: counts.get(category, 0) for category in CATEGORIES}
    known_total = len(results) - len(unknown_samples)
    report = {
        "schema": SCHEMA,
        "ok": True,
        "results": results,
        "tracking_items": tracking_items,
        "unknown_samples": unknown_samples,
        "summary": {
            "total": len(results),
            "unknown": len(unknown_samples),
            "tracking_items": len(tracking_items),
            "merged_duplicates": known_total - len(tracking_items),
            "body_revision_suggested": sum(1 for item in tracking_items if item["suggest_body_revision"]),
            "by_category": by_category,
        },
    }
    report, redacted_fields = redact_structure(report)
    report["redaction"] = {"fields": redacted_fields}
    return report


def validate_locate_input(data):
    if not isinstance(data, dict):
        raise InputError("fault sample input must be a JSON object")
    extra = set(data) - {"schema", "samples"}
    if extra:
        raise InputError(f"fault sample input has unknown fields: {', '.join(sorted(extra))}")
    if type(data.get("schema")) is not int or data["schema"] != SCHEMA:
        raise InputError("fault sample input schema must be 1")
    if not isinstance(data.get("samples"), list):
        raise InputError("fault sample input samples must be a list")
    return data["samples"]


def validate_ledger(data):
    if not isinstance(data, dict):
        raise InputError("regression ledger must be a JSON object")
    extra = set(data) - {"schema", "entries"}
    if extra:
        raise InputError(f"regression ledger has unknown fields: {', '.join(sorted(extra))}")
    if type(data.get("schema")) is not int or data["schema"] != SCHEMA:
        raise InputError("regression ledger schema must be 1")
    entries = data.get("entries")
    if not isinstance(entries, list):
        raise InputError("regression ledger entries must be a list")
    normalized = []
    allowed_entry = {
        "id", "key", "skill", "triggered_skill", "request", "kind", "source",
        "linked_questions", "snapshot_fingerprint", "note",
    }
    seen_keys = set()
    for position, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            raise InputError(f"ledger entry {position} must be an object")
        extra_fields = set(entry) - allowed_entry
        if extra_fields:
            raise InputError(f"ledger entry {position} has unknown fields: {', '.join(sorted(extra_fields))}")
        for key in ("id", "key", "skill", "triggered_skill", "request"):
            require_nonempty_str(entry.get(key), f"ledger entry {position} {key}")
        if entry["kind"] != "neighbor":
            raise InputError(f"ledger entry {position} kind must be neighbor")
        if entry.get("source") not in ("real", "synthetic"):
            raise InputError(f"ledger entry {position} source must be real or synthetic")
        snapshot_fingerprint = entry.get("snapshot_fingerprint")
        if not isinstance(snapshot_fingerprint, str) or not SHA256_RE.fullmatch(snapshot_fingerprint):
            raise InputError(f"ledger entry {position} snapshot_fingerprint must be a SHA-256 hex digest")
        linked = entry.get("linked_questions")
        if not isinstance(linked, list) or any(type(item) is not int for item in linked):
            raise InputError(f"ledger entry {position} linked_questions must be an integer list")
        if "note" in entry and not isinstance(entry["note"], str):
            raise InputError(f"ledger entry {position} note must be a string")
        if entry["key"] in seen_keys:
            raise InputError(f"ledger contains duplicate key: {entry['key']}")
        seen_keys.add(entry["key"])
        normalized.append(dict(entry))
    return {"schema": SCHEMA, "entries": normalized}


def read_ledger(path):
    target = Path(path)
    if not target.exists():
        return None
    if not target.is_file():
        raise InputError(f"regression ledger path is not a file: {target.name}")
    data = read_json_file(target, "regression ledger")
    return validate_ledger(data)


def register_regressions(deck, new_cases, existing_ledger=None):
    if not isinstance(new_cases, list):
        raise InputError("regression cases must be a list")
    ledger = validate_ledger(existing_ledger) if existing_ledger is not None else {
        "schema": SCHEMA,
        "entries": [],
    }
    known_skills = set(deck["skills"])
    neighbor_by_skill = {}
    for question in deck["questions"]:
        if question["kind"] == "neighbor":
            neighbor_by_skill.setdefault(question["skill"], []).append(question["id"])
    entries = [dict(entry) for entry in ledger["entries"]]
    existing_keys = {entry["key"] for entry in entries}
    created = []
    duplicates = []
    redaction_fields = 0
    allowed_case = {"skill", "request", "triggered_skill", "source", "note"}
    for position, case in enumerate(new_cases, 1):
        if not isinstance(case, dict):
            raise InputError(f"regression case {position} must be an object")
        extra = set(case) - allowed_case
        if extra:
            raise InputError(f"regression case {position} has unknown fields: {', '.join(sorted(extra))}")
        skill = require_nonempty_str(case.get("skill"), f"regression case {position} skill")
        triggered_skill = require_nonempty_str(
            case.get("triggered_skill"), f"regression case {position} triggered_skill"
        )
        request = require_nonempty_str(case.get("request"), f"regression case {position} request").strip()
        source = case.get("source")
        if source not in ("real", "synthetic"):
            raise InputError(f"regression case {position} source must be real or synthetic")
        note = case.get("note")
        if note is not None and not isinstance(note, str):
            raise InputError(f"regression case {position} note must be a string")
        if skill not in known_skills:
            raise InputError(f"regression case {position} skill is not in the deck: {skill}")
        if triggered_skill not in known_skills:
            raise InputError(
                f"regression case {position} triggered_skill is not in the deck: {triggered_skill}"
            )
        key_payload = {
            "skill": skill,
            "triggered_skill": triggered_skill,
            "request": request,
        }
        key = hashlib.sha256(
            json.dumps(key_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        entry_id = "fr-" + key[:16]
        if key in existing_keys:
            duplicates.append(entry_id)
            continue
        redacted_request, request_fields = redact_text(request)
        redaction_fields += request_fields
        entry = {
            "id": entry_id,
            "key": key,
            "skill": skill,
            "triggered_skill": triggered_skill,
            "request": redacted_request,
            "kind": "neighbor",
            "source": source,
            "linked_questions": sorted(neighbor_by_skill.get(skill, [])),
            "snapshot_fingerprint": deck["fingerprint"],
        }
        if note is not None:
            redacted_note, note_fields = redact_text(note)
            redaction_fields += note_fields
            entry["note"] = redacted_note
        entries.append(entry)
        existing_keys.add(key)
        created.append(entry_id)
    entries.sort(key=lambda item: item["key"])
    updated_ledger = {"schema": SCHEMA, "entries": entries}
    report = {
        "schema": SCHEMA,
        "ok": True,
        "summary": {
            "added": len(created),
            "duplicates": len(duplicates),
            "total": len(entries),
        },
        "created": created,
        "duplicates": duplicates,
    }
    updated_ledger, ledger_fields = redact_structure(updated_ledger)
    report, report_fields = redact_structure(report)
    report["redaction"] = {"fields": redaction_fields + ledger_fields + report_fields}
    return updated_ledger, report


def validate_regression_input(data):
    if not isinstance(data, dict):
        raise InputError("regression records input must be a JSON object")
    extra = set(data) - {"schema", "cases"}
    if extra:
        raise InputError(f"regression records input has unknown fields: {', '.join(sorted(extra))}")
    if type(data.get("schema")) is not int or data["schema"] != SCHEMA:
        raise InputError("regression records input schema must be 1")
    if not isinstance(data.get("cases"), list):
        raise InputError("regression records input cases must be a list")
    return data["cases"]


def default_cases():
    return ROOT / "docs/skill-evals.md"


def add_common_deck_options(parser):
    parser.add_argument("--cases", type=Path, default=default_cases(), help="Markdown question deck")
    parser.add_argument("--catalog", type=Path, default=ROOT, help="Repository snapshot providing skills")


def add_json_option(parser):
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="emit structured JSON output")


class CliParser(argparse.ArgumentParser):
    def error(self, message):
        raise InputError(message)


def build_parser():
    parser = CliParser(
        prog="skills_routing.py",
        description="Offline KR1.2 routing snapshot, blind scoring, LOOP-01 localization and regression ledger.",
    )
    parser.add_argument("--json", action="store_true", help="emit structured JSON output")
    subparsers = parser.add_subparsers(dest="command", parser_class=CliParser)

    snapshot = subparsers.add_parser("snapshot", help="build or check a fixed question snapshot")
    add_common_deck_options(snapshot)
    snapshot.add_argument("--min-cases", type=int, default=DEFAULT_MIN_CASES,
                          help="fail closed when fewer questions are generated; ignored by --check (default: 63)")
    snapshot.add_argument("--out", type=Path, help="write the snapshot manifest to this path")
    snapshot.add_argument("--check", type=Path, help="compare the current deck with a pinned manifest")
    add_json_option(snapshot)

    score = subparsers.add_parser("score", help="score a blind routing record against the deck")
    add_common_deck_options(score)
    score.add_argument("--record", type=Path, required=True, help="blind record JSON file")
    score.add_argument("--out", type=Path, help="write the review report to this path")
    add_json_option(score)

    locate = subparsers.add_parser("locate", help="classify injected faults into LOOP-01 stages")
    locate.add_argument("--input", type=Path, required=True, help="fault sample JSON file")
    locate.add_argument("--out", type=Path, help="write the localization report to this path")
    add_json_option(locate)

    regress = subparsers.add_parser("regress", help="register false-trigger regression cases")
    add_common_deck_options(regress)
    regress.add_argument("--ledger", type=Path, required=True, help="regression ledger JSON file")
    regress.add_argument("--records", type=Path, required=True, help="new false-trigger records JSON file")
    add_json_option(regress)

    status = subparsers.add_parser("status", help="summarize snapshot thresholds and ledger state")
    add_common_deck_options(status)
    status.add_argument("--min-cases", type=int, default=DEFAULT_MIN_CASES,
                        help="fail closed when fewer questions are parsed (default: 63)")
    status.add_argument("--ledger", type=Path, help="optional regression ledger JSON file")
    add_json_option(status)
    return parser


def emit_human(command, payload):
    lines = []
    if command == "snapshot":
        if "drift" in payload:
            lines.append(f"snapshot check: {'ok' if payload['ok'] else 'drift'}")
            for reason in payload["reasons"]:
                lines.append(f"  - {reason}")
        elif "failures" in payload:
            lines.append("snapshot failed: " + ", ".join(payload["failures"]))
        else:
            distribution = payload["distribution"]
            lines.append(
                f"snapshot: {payload['total']} questions, {payload['skill_count']} skills, "
                f"positive={distribution['positive']} neighbor={distribution['neighbor']} "
                f"boundary={distribution['boundary']}"
            )
            lines.append(f"fingerprint: {payload['fingerprint']}")
    elif command == "score":
        summary = payload["summary"]
        lines.append(f"blind score: {payload['conclusion']}")
        lines.append(
            f"positive {summary['positive']['hits']}/{summary['positive']['total']} "
            f"neighbor false triggers {summary['neighbor']['false_triggers']}/{summary['neighbor']['total']} "
            f"boundary consistent {summary['boundary']['consistent']}/{summary['boundary']['total']}"
        )
        if payload["failures"]:
            lines.append("failures: " + ", ".join(payload["failures"]))
    elif command == "locate":
        for item in payload["results"]:
            lines.append(f"{item['id']}: {item['category']} ({item['confidence']})")
        lines.append(
            f"tracking items: {payload['summary']['tracking_items']}, "
            f"merged duplicates: {payload['summary']['merged_duplicates']}, "
            f"unknown: {payload['summary']['unknown']}"
        )
    elif command == "regress":
        summary = payload["summary"]
        lines.append(
            f"regression ledger: added={summary['added']} duplicates={summary['duplicates']} "
            f"total={summary['total']}"
        )
    elif command == "status":
        snapshot = payload["snapshot"]
        lines.append(
            f"snapshot: {snapshot['total']} questions, distribution={snapshot['distribution']}"
        )
        lines.append(
            f"thresholds: positive>={payload['thresholds']['positive_min_rate']} "
            f"neighbor<={payload['thresholds']['neighbor_max_false_trigger_rate']}"
        )
        lines.append(
            f"ledger: exists={payload['ledger']['exists']} total={payload['ledger']['total']}"
        )
    write_text(sys.stdout, "\n".join(lines) + "\n")


def run_command(args):
    command = args.command
    if command == "snapshot":
        if args.out is not None and args.check is not None:
            raise InputError("--out and --check cannot be combined")
        min_cases = 0 if args.check is not None else args.min_cases
        try:
            deck = build_deck(args.catalog, args.cases, min_cases=min_cases)
        except EvaluationError as exc:
            payload = {"schema": SCHEMA, "ok": False, "failures": exc.failures}
            if args.json:
                emit_json(payload)
            else:
                emit_human(command, payload)
            return EXIT_FAIL
        if args.check is not None:
            pinned = read_json_file(args.check, "snapshot manifest")
            report = check_snapshot(deck, pinned)
            if args.json:
                emit_json(report)
            else:
                emit_human(command, report)
            return EXIT_OK if report["ok"] else EXIT_FAIL
        manifest = build_manifest(deck)
        if args.out is not None:
            write_json_file(args.out, manifest)
        if args.json:
            emit_json(manifest)
        else:
            emit_human(command, manifest)
        return EXIT_OK
    if command == "score":
        deck = build_deck(args.catalog, args.cases, min_cases=0)
        record = read_json_file(args.record, "blind record")
        report = evaluate_record(deck, record)
        if args.out is not None:
            write_json_file(args.out, report)
        if args.json:
            emit_json(report)
        else:
            emit_human(command, report)
        return EXIT_OK if report["ok"] else EXIT_FAIL
    if command == "locate":
        data = read_json_file(args.input, "fault sample input")
        samples = validate_locate_input(data)
        report = locate_samples(samples)
        if args.out is not None:
            write_json_file(args.out, report)
        if args.json:
            emit_json(report)
        else:
            emit_human(command, report)
        return EXIT_OK
    if command == "regress":
        deck = build_deck(args.catalog, args.cases, min_cases=0)
        data = read_json_file(args.records, "regression records")
        cases = validate_regression_input(data)
        existing = read_ledger(args.ledger)
        ledger, report = register_regressions(deck, cases, existing)
        if existing is None or report["summary"]["added"] > 0:
            write_json_file(args.ledger, ledger)
        if args.json:
            emit_json(report)
        else:
            emit_human(command, report)
        return EXIT_OK
    if command == "status":
        try:
            deck = build_deck(args.catalog, args.cases, min_cases=args.min_cases)
        except EvaluationError as exc:
            payload = {"schema": SCHEMA, "ok": False, "failures": exc.failures}
            if args.json:
                emit_json(payload)
            else:
                emit_human(command, payload)
            return EXIT_FAIL
        ledger_info = {"exists": False, "total": 0}
        if args.ledger is not None:
            ledger = read_ledger(args.ledger)
            if ledger is not None:
                ledger_info = {"exists": True, "total": len(ledger["entries"])}
        payload = {
            "schema": SCHEMA,
            "ok": True,
            "snapshot": {
                "total": deck["total"],
                "skill_count": deck["skill_count"],
                "distribution": deck["distribution"],
                "fingerprint": deck["fingerprint"],
                "source": deck["source"],
            },
            "thresholds": {
                "positive_min_rate": POSITIVE_MIN_PERCENT / 100,
                "neighbor_max_false_trigger_rate": NEIGHBOR_MAX_PERCENT / 100,
                "boundary_rule": "written-consistent",
            },
            "ledger": ledger_info,
        }
        payload, redacted_fields = redact_structure(payload)
        payload["redaction"] = {"fields": redacted_fields}
        if args.json:
            emit_json(payload)
        else:
            emit_human(command, payload)
        return EXIT_OK
    raise InputError("a subcommand is required (snapshot, score, locate, regress, status)")


def configure_streams():
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="strict")
            except (ValueError, OSError):
                pass


def main(argv=None):
    configure_streams()
    raw_args = list(sys.argv[1:] if argv is None else argv)
    json_mode = "--json" in raw_args
    parser = build_parser()
    try:
        args = parser.parse_args(raw_args)
        if not hasattr(args, "json"):
            args.json = json_mode
        json_mode = bool(args.json)
        return run_command(args)
    except InputError as exc:
        emit_error(str(exc), json_mode=json_mode)
        return EXIT_INPUT


if __name__ == "__main__":
    sys.exit(main())
