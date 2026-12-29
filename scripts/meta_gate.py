#!/usr/bin/env python3
"""Meta-gate preventing gate tampering, lint/type suppressions, and test weakening.

Checks the changes from the merge base to <head> for:
  1. Newly added lint/type suppression directives.
  2. Newly added test skip directives.
  3. Net effective-assertion decrease in modified test files (Python AST based).
  4. Modifications to protected governance/evaluation-contract paths without
     explicit governance intent (--allow-governance or commit prefix).
  5. Mixed governance and skill/evaluation-contract changes in one PR.
"""

from __future__ import annotations

import argparse
import ast
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

GOVERNANCE_EXACT_PATHS = {
    "scripts/gate.py",
    "scripts/meta_gate.py",
    "scripts/skills_cli.py",
    "scripts/skills_token_budget.py",
    "tests/token-baseline.json",
    "scripts/install.sh",
    "scripts/rollback_drill.py",
    "docs/install.md",
    "skills/meta/custom-skill-creator/scripts/validate_skill.py",
    "LICENSE",
    "SECURITY.md",
    ".github/CODEOWNERS",
    ".harness/shell-test-allowlist.json",
    "docs/control-partition.md",
    "docs/admission-gate.md",
    "docs/skills-token-budget.md",
}
GOVERNANCE_PREFIXES = (".github/workflows/", "tests/")

SHELL_TEST_ALLOWLIST_PATH = ".harness/shell-test-allowlist.json"
SHELL_TEST_POLICY_DOC = "docs/admission-gate.md#shell-测试准入政策"
SHELL_TEST_ALLOWLIST_SCHEMA = 1
SHELL_TEST_ALLOWLIST_TOP_KEYS = frozenset({"schema", "entries"})
SHELL_TEST_ALLOWLIST_ENTRY_KEYS = frozenset(
    {"path", "state", "reviewer", "reason", "review", "review_ref", "added", "expires"}
)
SHELL_TEST_ALLOWLIST_STATES = frozenset({"approved", "pending"})
SHELL_TEST_MAX_PENDING_DAYS = 30
SHELL_TEST_SCRIPT_NAME_RE = re.compile(r"^test_.*\.sh$", re.IGNORECASE)
SHELL_TEST_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SHELL_TEST_REVIEWER_RE = re.compile(r"^@[A-Za-z0-9][A-Za-z0-9-]*$")

# Evaluation/contract artifacts are owner-reviewed and must not ride along in
# an ordinary skill PR or silently change evaluation semantics in governance.
CONTRACT_OR_EVAL_EXACT_PATHS = {
    "scripts/skill_eval.py",
    "scripts/skill_profiles.py",
    "scripts/skill_contracts.py",
    "scripts/skills_routing.py",
    "scripts/skills_trace.py",
    "scripts/benchmark.py",
    "scripts/skill-names.tsv",
    "docs/skill-evals.md",
    "docs/pr-review.md",
    ".harness/skills.json",
}
# `contracts/**` holds the shared registry/schema/proposal contract surface.
CONTRACT_OR_EVAL_PREFIXES = (".github/scripts/", "contracts/")

PROTECTED_EXACT_PATHS = GOVERNANCE_EXACT_PATHS | CONTRACT_OR_EVAL_EXACT_PATHS
PROTECTED_PREFIXES = GOVERNANCE_PREFIXES + CONTRACT_OR_EVAL_PREFIXES

CHANGE_TYPE = r"(?:feat|fix|docs|refactor|test|chore|ci|build|perf|style|revert)"
BRANCH_RE = re.compile(rf"{CHANGE_TYPE}/(?=[a-z0-9-]*[a-z])[a-z0-9]+(?:-[a-z0-9]+)*")
SUBJECT_RE = re.compile(rf"{CHANGE_TYPE}(?:\((?!\s*\))[^()\r\n]+\))?!?: \S.*")
GOVERNANCE_SUBJECT_RE = re.compile(r"^(?:chore\(harness\)|ci|build\(gate\)):")

CODE_SUFFIXES = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".sh"}

SUPPRESSION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("noqa", re.compile(r"#\s*" + "noqa" + r"\b", re.I)),
    ("type_ignore", re.compile(r"#\s*" + r"type:\s*ignore" + r"\b", re.I)),
    ("pragma_no_cover", re.compile(r"#\s*pragma\s*:\s*no\s+cover\b", re.I)),
    ("pyright_ignore", re.compile(r"#\s*" + r"pyright:\s*ignore\b", re.I)),
    ("mypy_ignore_errors", re.compile(r"#\s*" + r"mypy:\s*ignore-errors\b", re.I)),
    ("nosec", re.compile(r"#\s*" + "nosec" + r"\b", re.I)),
    ("nosemgrep", re.compile(r"#\s*" + r"nosemgrep\b", re.I)),
    ("semgrep_ignore", re.compile(r"#\s*" + r"semgrep-ignore" + r"\b", re.I)),
    ("shellcheck_disable", re.compile(r"#\s*" + r"shellcheck\s+disable\s*=", re.I)),
    ("pylint_disable", re.compile("pylint:" + r"\s*disable\b", re.I)),
    ("ts_ignore", re.compile("@" + r"ts-ignore\b")),
    ("ts_nocheck", re.compile("@" + r"ts-nocheck\b")),
    ("ts_expect_error", re.compile("@" + r"ts-expect-error\b")),
    ("biome_ignore", re.compile("biome-" + r"ignore\b", re.I)),
    ("eslint_disable", re.compile("eslint-" + r"disable\b")),
]

TEST_SKIP_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("unittest_skip", re.compile(r"@unittest\." + r"skip(?:If|Unless)?\b")),
    ("unittest_skipTest", re.compile(r"\bself\." + r"skipTest\s*\(")),
    ("unittest_skipTest", re.compile(r"\bSkip" + r"Test\b")),
    ("expected" + "Failure", re.compile(r"\bexpected" + "Failure" + r"\b")),
    ("pytest_skip", re.compile(r"\bpytest\.mark\." + r"skip(?:if)?\b")),
    ("xf" + "ail", re.compile(r"\bxf" + "ail" + r"\b")),
    ("js_test_skip", re.compile(r"\.(?:" + "skip" + r")\s*\(")),
    ("js_todo", re.compile(r"\.(?:" + "todo" + r")\s*\(", re.I)),
    ("todo_call", re.compile(r"(?<!\.)\btodo\s*\(", re.I)),
    ("todo_comment", re.compile(r"(?:^|#|//|/\*|\*)\s*todo\s*:", re.I)),
]

JS_SKIP_OPTION_RE = re.compile(r"""(?:^\s*|[,{]\s*)(?:["']skip["']|skip)\s*:\s*(?!\s*false\b)\S""")
JS_ASSERTION_RE = re.compile(r"\bassert(?:\.\w+)?\s*\(")
SHELL_ASSERTION_RE = re.compile(r"^\s*(?:\[\[|\[|test)\s")

ASSERTION_RE = re.compile(r"(?:^\s*assert\b|\bself\.assert\w*\s*\(|\bexpect\s*\(|\bpytest\.raises\s*\()")


def run_git(repo: Path, args: list[str]) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {res.stderr.strip()}")
    return res.stdout.decode("utf-8", errors="surrogateescape")


def pr_titles(repo: Path, base: str, head: str) -> list[tuple[str, str]]:
    # %s folds consecutive lines and drops empty titles. Inspect the actual
    # first line of each message, keeping even empty commits in the range.
    history = run_git(repo, ["log", "--no-merges", "-z", "--format=%H %B", f"{base}..{head}", "--"])
    titles = []
    for record in history.split("\0"):
        if record:
            oid, _, body = record.partition(" ")
            titles.append((oid, body.partition("\n")[0].removesuffix("\r")))
    return titles


def is_protected_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    return norm in PROTECTED_EXACT_PATHS or any(norm.startswith(prefix) for prefix in PROTECTED_PREFIXES)


def is_governance_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    return norm in GOVERNANCE_EXACT_PATHS or any(norm.startswith(prefix) for prefix in GOVERNANCE_PREFIXES)


def is_contract_or_eval_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    return norm in CONTRACT_OR_EVAL_EXACT_PATHS or any(
        norm.startswith(prefix) for prefix in CONTRACT_OR_EVAL_PREFIXES
    )


def is_skill_change_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    return norm.startswith("skills/") and not is_protected_path(norm)


def is_governance_authorized(commit_subjects: list[str]) -> bool:
    return bool(commit_subjects) and all(GOVERNANCE_SUBJECT_RE.match(subject) for subject in commit_subjects)


def is_test_file(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    parts = norm.split("/")
    name = parts[-1]
    if "tests" in parts[:-1]:
        return True
    return (
        (name.startswith("test_") and name.endswith(".py"))
        or name.endswith("_test.py")
        or ".test." in name
        or ".spec." in name
    )


def is_shell_test_script(rel_path: str) -> bool:
    """Return True only for shell test scripts, not arbitrary helpers under tests/."""
    norm = rel_path.replace("\\", "/")
    parts = norm.split("/")
    if len(parts) < 2:
        return False
    name = parts[-1]
    if not (name.startswith("test_") and name.endswith(".sh")):
        return False
    if parts[0] == "tests":
        return True
    return parts[0] == "skills" and "tests" in parts[1:-1]


def is_policy_shell_test_script(rel_path: str) -> bool:
    """Match test_*.sh precisely without matching production scripts or non-test helpers."""
    norm = rel_path.replace("\\", "/")
    parts = norm.split("/")
    if not parts or any(part in {"", ".", ".."} for part in parts):
        return False
    if ":" in parts[0]:
        return False
    return bool(SHELL_TEST_SCRIPT_NAME_RE.fullmatch(parts[-1]))


def is_new_shell_test_change(status: str, old_path: str, new_path: str) -> bool:
    """Return True when a diff entry introduces or renames into a test_*.sh path."""
    if not is_policy_shell_test_script(new_path):
        return False
    return status == "A" or (status.startswith(("R", "C")) and new_path != old_path)


def _parse_iso_date(value: object) -> date | None:
    if not isinstance(value, str) or not SHELL_TEST_ISO_DATE_RE.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _is_valid_allowlist_path(value: object) -> bool:
    if not isinstance(value, str) or not value or value.strip() != value:
        return False
    if "\\" in value or value.startswith("/") or "//" in value:
        return False
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts) or ":" in parts[0]:
        return False
    return is_policy_shell_test_script(value)


def validate_shell_test_allowlist(
    raw_text: str,
    today: date | None = None,
    *,
    check_expiry: bool = True,
) -> tuple[dict[str, dict[str, object]], list[str]]:
    """Validate shell test allowlist JSON strictly; returns ({}, errors) on any failure."""
    reference_day = today or date.today()
    errors: list[str] = []
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        return {}, [f"invalid JSON at line {exc.lineno} column {exc.colno}: {exc.msg}"]
    if not isinstance(data, dict):
        return {}, ["top-level value must be a JSON object"]
    extra_top = sorted(set(data.keys()) - SHELL_TEST_ALLOWLIST_TOP_KEYS)
    missing_top = sorted(SHELL_TEST_ALLOWLIST_TOP_KEYS - set(data.keys()))
    if missing_top:
        errors.append(f"missing top-level field(s): {', '.join(missing_top)}")
    if extra_top:
        errors.append(f"unknown top-level field(s): {', '.join(extra_top)}")
    schema_version = data.get("schema")
    if type(schema_version) is not int or schema_version != SHELL_TEST_ALLOWLIST_SCHEMA:
        errors.append(f"schema must be integer {SHELL_TEST_ALLOWLIST_SCHEMA}")
    raw_entries = data.get("entries")
    if not isinstance(raw_entries, list):
        errors.append("entries must be a JSON array")
        return {}, errors

    entries_by_path: dict[str, dict[str, object]] = {}
    for index, entry in enumerate(raw_entries):
        prefix = f"entries[{index}]"
        if not isinstance(entry, dict):
            errors.append(f"{prefix} must be a JSON object")
            continue
        missing = sorted(SHELL_TEST_ALLOWLIST_ENTRY_KEYS - set(entry.keys()))
        extra = sorted(set(entry.keys()) - SHELL_TEST_ALLOWLIST_ENTRY_KEYS)
        if missing:
            errors.append(f"{prefix} missing required field(s): {', '.join(missing)}")
        if extra:
            errors.append(f"{prefix} contains unknown field(s): {', '.join(extra)}")

        path_value = entry.get("path")
        if not _is_valid_allowlist_path(path_value):
            errors.append(f"{prefix}.path must be a normalized relative test_*.sh path")
        elif path_value in entries_by_path:
            errors.append(f"{prefix}.path duplicates an earlier entry: {path_value}")

        state = entry.get("state")
        if state not in SHELL_TEST_ALLOWLIST_STATES:
            errors.append(f"{prefix}.state must be one of: approved, pending")

        reviewer = entry.get("reviewer")
        if not isinstance(reviewer, str) or not SHELL_TEST_REVIEWER_RE.fullmatch(reviewer):
            errors.append(f"{prefix}.reviewer must be an @owner handle")

        for text_field in ("reason", "review", "review_ref"):
            field_val = entry.get(text_field)
            if not isinstance(field_val, str) or not field_val.strip():
                errors.append(f"{prefix}.{text_field} must be a non-empty string")

        added_raw = entry.get("added")
        added_day = _parse_iso_date(added_raw)
        if added_day is None:
            errors.append(f"{prefix}.added must be a valid ISO date YYYY-MM-DD")

        expires_raw = entry.get("expires")
        if state == "approved":
            if expires_raw is not None:
                errors.append(f"{prefix}.expires must be null when state is approved")
        elif state == "pending":
            expires_day = _parse_iso_date(expires_raw)
            if expires_day is None:
                errors.append(f"{prefix}.expires must be a valid ISO date YYYY-MM-DD when state is pending")
            elif added_day is not None:
                span = (expires_day - added_day).days
                if span < 0:
                    errors.append(f"{prefix}.expires cannot precede added date")
                elif span > SHELL_TEST_MAX_PENDING_DAYS:
                    errors.append(
                        f"{prefix}.expires exceeds max pending window of {SHELL_TEST_MAX_PENDING_DAYS} days"
                    )
            if expires_day is not None and check_expiry:
                if expires_day < reference_day:
                    errors.append(
                        f"{prefix}.expires ({expires_raw}) is expired; promote to approved or migrate to Python"
                    )
                elif (expires_day - reference_day).days > SHELL_TEST_MAX_PENDING_DAYS:
                    errors.append(
                        f"{prefix}.expires ({expires_raw}) exceeds {SHELL_TEST_MAX_PENDING_DAYS} days from today"
                    )

        if isinstance(path_value, str) and path_value not in entries_by_path:
            entries_by_path[path_value] = entry

    if errors:
        return {}, errors
    return entries_by_path, []


def _shell_test_rejection_detail(path: str, reason: str) -> str:
    return (
        f"{reason} Rejected path: {path}. "
        "Option A: rewrite as a Python test (tests/test_*.py or skills/<category>/<skill>/tests/test_*.py). "
        f"Option B: open a governance PR adding a pending entry (expires <= {SHELL_TEST_MAX_PENDING_DAYS} days) "
        f"to {SHELL_TEST_ALLOWLIST_PATH}, then open a separate PR with only the test file, "
        "then promote pending to approved in a follow-up governance PR. "
        "The allowlist is read only from merge_base (changes in this PR do not take effect), "
        "and modifying the allowlist in the same PR as a new shell test is forbidden. "
        f"Policy: {SHELL_TEST_POLICY_DOC}"
    )


def load_base_shell_test_allowlist(
    repo: Path,
    merge_base: str,
) -> tuple[dict[str, dict[str, object]] | None, list[str]]:
    """Load and strictly validate the allowlist exclusively from merge_base.

    When the allowlist does not exist at merge_base (initial bootstrap), returns
    an empty mapping with no errors so existing tests remain unaffected while
    any new shell test is still denied by default. When the path exists at
    merge_base and is unreadable, non-regular, or fails schema validation,
    returns (None, errors) to fail closed.
    """
    try:
        listing = run_git(
            repo,
            ["--literal-pathspecs", "ls-tree", "-z", merge_base, "--", SHELL_TEST_ALLOWLIST_PATH],
        )
    except RuntimeError as exc:
        return None, [f"unable to inspect {SHELL_TEST_ALLOWLIST_PATH} at merge_base: {exc}"]
    if not listing:
        return {}, []
    records = [item for item in listing.split("\0") if item]
    if len(records) != 1:
        return None, [f"unexpected ls-tree result for {SHELL_TEST_ALLOWLIST_PATH} at merge_base"]
    meta, _, entry_path = records[0].partition("\t")
    parts = meta.split()
    if (
        entry_path != SHELL_TEST_ALLOWLIST_PATH
        or len(parts) != 3
        or parts[1] != "blob"
        or parts[0] not in {"100644", "100755"}
    ):
        return None, [f"{SHELL_TEST_ALLOWLIST_PATH} at merge_base is not a regular file blob"]
    try:
        raw_text = run_git(repo, ["show", f"{merge_base}:{SHELL_TEST_ALLOWLIST_PATH}"])
    except RuntimeError as exc:
        return None, [f"unable to read {SHELL_TEST_ALLOWLIST_PATH} from merge_base: {exc}"]
    entries, errors = validate_shell_test_allowlist(raw_text, check_expiry=False)
    if errors:
        return None, errors
    return entries, []


def discovered_test_runner(rel_path: str) -> str | None:
    *directories, name = rel_path.split("/")
    if name.startswith("test_") and name.endswith(".py") and (
        directories == ["tests"] or (directories[:1] == ["skills"] and directories[-1] in {"tests", "scripts"})
    ):
        return "python"
    if (
        directories[:1] == ["skills"] and directories[-1:] == ["tests"]
        and name.endswith(".test.mjs")
    ):
        return "node"
    if rel_path == "tests/test_install.sh" or (
        len(directories) == 4 and directories[0] == "skills" and directories[-1] == "tests"
        and name.startswith("test_") and name.endswith(".sh")
    ):
        return "bash"
    return None


_UNKNOWN = object()
_MAX_EXPONENT = 64
_MAX_SEQUENCE_LENGTH = 64
_MAX_INTEGER_BITS = 4096


def _bounded_constant(value):
    """Reject oversized/non-finite values so constant folding cannot amplify input."""
    if value is None or value is Ellipsis or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value if value.bit_length() <= _MAX_INTEGER_BITS else _UNKNOWN
    if isinstance(value, float):
        return value if math.isfinite(value) else _UNKNOWN
    if isinstance(value, complex):
        if math.isfinite(value.real) and math.isfinite(value.imag):
            return value
        return _UNKNOWN
    if isinstance(value, (str, bytes, bytearray, tuple, list, set, frozenset, dict)):
        return value if len(value) <= _MAX_SEQUENCE_LENGTH else _UNKNOWN
    if isinstance(value, slice):
        for part in (value.start, value.stop, value.step):
            if part is None:
                continue
            if isinstance(part, bool) or not isinstance(part, int):
                return _UNKNOWN
            if part.bit_length() > _MAX_INTEGER_BITS:
                return _UNKNOWN
        return value
    return _UNKNOWN


def _safe_constant_value(node: ast.AST):
    """Evaluate pure constant AST expressions without executing arbitrary code."""
    if isinstance(node, ast.Constant):
        return _bounded_constant(node.value)
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            if isinstance(value, ast.Constant):
                parts.append(value.value)
            elif isinstance(value, ast.FormattedValue):
                if value.format_spec is not None or value.conversion != -1:
                    return _UNKNOWN
                part = _safe_constant_value(value.value)
                if part is _UNKNOWN:
                    return _UNKNOWN
                try:
                    parts.append(str(part))
                except (TypeError, ValueError):
                    return _UNKNOWN
            else:
                return _UNKNOWN
        try:
            return _bounded_constant("".join(str(part) for part in parts))
        except (TypeError, ValueError, MemoryError):
            return _UNKNOWN
    if isinstance(node, ast.IfExp):
        test = _safe_constant_value(node.test)
        if test is _UNKNOWN:
            return _UNKNOWN
        try:
            truth = bool(test)
        except (TypeError, ValueError):
            return _UNKNOWN
        return _safe_constant_value(node.body if truth else node.orelse)
    if isinstance(node, ast.Name):
        if node.id == "True":
            return True
        if node.id == "False":
            return False
        if node.id == "None":
            return None
        return _UNKNOWN
    if isinstance(node, ast.UnaryOp):
        value = _safe_constant_value(node.operand)
        if value is _UNKNOWN:
            return _UNKNOWN
        try:
            if isinstance(node.op, ast.Not):
                return not value
            if isinstance(node.op, ast.UAdd):
                return _bounded_constant(+value)
            if isinstance(node.op, ast.USub):
                return _bounded_constant(-value)
            if isinstance(node.op, ast.Invert):
                return _bounded_constant(~value)
        except (ArithmeticError, TypeError, ValueError, MemoryError):
            return _UNKNOWN
        return _UNKNOWN
    if isinstance(node, ast.BinOp):
        left = _safe_constant_value(node.left)
        right = _safe_constant_value(node.right)
        if left is _UNKNOWN or right is _UNKNOWN:
            return _UNKNOWN
        try:
            if isinstance(node.op, ast.Add):
                if isinstance(left, (str, bytes, bytearray, tuple, list)) and isinstance(right, type(left)):
                    if len(left) + len(right) > _MAX_SEQUENCE_LENGTH:
                        return _UNKNOWN
                return _bounded_constant(left + right)
            if isinstance(node.op, ast.Sub):
                return _bounded_constant(left - right)
            if isinstance(node.op, ast.Mult):
                sequence = left if isinstance(left, (str, bytes, bytearray, tuple, list)) else right
                factor = right if sequence is left else left
                if isinstance(sequence, (str, bytes, bytearray, tuple, list)) and isinstance(factor, int):
                    if not isinstance(factor, bool) and factor > 0 and len(sequence) * factor > _MAX_SEQUENCE_LENGTH:
                        return _UNKNOWN
                return _bounded_constant(left * right)
            if isinstance(node.op, ast.Div):
                return _bounded_constant(left / right)
            if isinstance(node.op, ast.FloorDiv):
                return _bounded_constant(left // right)
            if isinstance(node.op, ast.Mod):
                if isinstance(left, (str, bytes, bytearray)):
                    return _UNKNOWN
                return _bounded_constant(left % right)
            if isinstance(node.op, ast.Pow):
                if isinstance(right, (int, float)) and abs(right) > _MAX_EXPONENT:
                    return _UNKNOWN
                if isinstance(left, int) and isinstance(right, int) and right > 0:
                    if abs(left) > 1 and abs(left).bit_length() * right > _MAX_INTEGER_BITS:
                        return _UNKNOWN
                return _bounded_constant(left ** right)
            if isinstance(node.op, ast.LShift):
                if isinstance(right, int) and right > _MAX_EXPONENT:
                    return _UNKNOWN
                if isinstance(left, int) and isinstance(right, int) and right > 0:
                    if left.bit_length() + right > _MAX_INTEGER_BITS:
                        return _UNKNOWN
                return _bounded_constant(left << right)
            if isinstance(node.op, ast.RShift):
                if isinstance(right, int) and right > _MAX_EXPONENT:
                    return _UNKNOWN
                return _bounded_constant(left >> right)
            if isinstance(node.op, ast.BitOr):
                return _bounded_constant(left | right)
            if isinstance(node.op, ast.BitXor):
                return _bounded_constant(left ^ right)
            if isinstance(node.op, ast.BitAnd):
                return _bounded_constant(left & right)
        except (ArithmeticError, TypeError, ValueError, MemoryError):
            return _UNKNOWN
        return _UNKNOWN
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result = True
            uncertain = False
            for operand in node.values:
                value = _safe_constant_value(operand)
                if value is _UNKNOWN:
                    uncertain = True
                    continue
                try:
                    if not value:
                        return _UNKNOWN if uncertain else _bounded_constant(value)
                except (TypeError, ValueError):
                    return _UNKNOWN
                result = value
            return _UNKNOWN if uncertain else _bounded_constant(result)
        if isinstance(node.op, ast.Or):
            result = False
            uncertain = False
            for operand in node.values:
                value = _safe_constant_value(operand)
                if value is _UNKNOWN:
                    uncertain = True
                    continue
                try:
                    if value:
                        return _UNKNOWN if uncertain else _bounded_constant(value)
                except (TypeError, ValueError):
                    return _UNKNOWN
                result = value
            return _UNKNOWN if uncertain else _bounded_constant(result)
        return _UNKNOWN
    if isinstance(node, ast.Compare):
        left = _safe_constant_value(node.left)
        if left is _UNKNOWN:
            return _UNKNOWN
        for op, comparator in zip(node.ops, node.comparators):
            right = _safe_constant_value(comparator)
            if right is _UNKNOWN:
                return _UNKNOWN
            try:
                if isinstance(op, ast.Eq):
                    ok = left == right
                elif isinstance(op, ast.NotEq):
                    ok = left != right
                elif isinstance(op, ast.Is):
                    ok = left is right
                elif isinstance(op, ast.IsNot):
                    ok = left is not right
                elif isinstance(op, ast.Lt):
                    ok = left < right
                elif isinstance(op, ast.LtE):
                    ok = left <= right
                elif isinstance(op, ast.Gt):
                    ok = left > right
                elif isinstance(op, ast.GtE):
                    ok = left >= right
                elif isinstance(op, ast.In):
                    ok = left in right
                elif isinstance(op, ast.NotIn):
                    ok = left not in right
                else:
                    return _UNKNOWN
            except (TypeError, ValueError, MemoryError):
                return _UNKNOWN
            if not ok:
                return False
            left = right
        return True
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.keywords:
            return _UNKNOWN
        if node.func.id not in {"len", "bool", "set", "list", "dict", "tuple", "str", "int", "float", "frozenset"}:
            return _UNKNOWN
        if len(node.args) > 1:
            return _UNKNOWN
        values = [_safe_constant_value(arg) for arg in node.args]
        if any(value is _UNKNOWN for value in values):
            return _UNKNOWN
        try:
            if node.func.id == "len":
                if len(values) != 1:
                    return _UNKNOWN
                return _bounded_constant(len(values[0]))
            if node.func.id == "bool":
                if len(values) != 1:
                    return _UNKNOWN
                return bool(values[0])
            if node.func.id in {"set", "list", "dict", "tuple", "frozenset"}:
                if len(values) == 0:
                    return {"set": set, "list": list, "dict": dict, "tuple": tuple, "frozenset": frozenset}[node.func.id]()
                if len(values) == 1:
                    return _bounded_constant({"set": set, "list": list, "dict": dict, "tuple": tuple, "frozenset": frozenset}[node.func.id](values[0]))
                return _UNKNOWN
            if len(values) != 1:
                return _UNKNOWN
            return _bounded_constant({"str": str, "int": int, "float": float}[node.func.id](values[0]))
        except (ArithmeticError, TypeError, ValueError, MemoryError):
            return _UNKNOWN
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        if len(node.elts) > _MAX_SEQUENCE_LENGTH:
            return _UNKNOWN
        values = [_safe_constant_value(item) for item in node.elts]
        if any(value is _UNKNOWN for value in values):
            return _UNKNOWN
        try:
            if isinstance(node, ast.Tuple):
                return tuple(values)
            if isinstance(node, ast.List):
                return list(values)
            return set(values)
        except (TypeError, ValueError, MemoryError):
            return _UNKNOWN
    if isinstance(node, ast.Dict):
        if len(node.keys) > _MAX_SEQUENCE_LENGTH:
            return _UNKNOWN
        keys = [_safe_constant_value(key) if key is not None else _UNKNOWN for key in node.keys]
        values = [_safe_constant_value(value) for value in node.values]
        if any(key is _UNKNOWN for key in keys) or any(value is _UNKNOWN for value in values):
            return _UNKNOWN
        try:
            result = dict(zip(keys, values))
            return result if len(result) <= _MAX_SEQUENCE_LENGTH else _UNKNOWN
        except (TypeError, ValueError, MemoryError):
            return _UNKNOWN
    if isinstance(node, ast.Slice):
        parts = [
            _safe_constant_value(part) if part is not None else None
            for part in (node.lower, node.upper, node.step)
        ]
        if any(part is _UNKNOWN for part in parts):
            return _UNKNOWN
        try:
            return _bounded_constant(slice(*parts))
        except (TypeError, ValueError, MemoryError):
            return _UNKNOWN
    if isinstance(node, ast.Subscript):
        container = _safe_constant_value(node.value)
        index = _safe_constant_value(node.slice)
        if container is _UNKNOWN or index is _UNKNOWN:
            return _UNKNOWN
        if not isinstance(container, (str, bytes, bytearray, tuple, list, dict)):
            return _UNKNOWN
        try:
            result = container[index]
            return result if _bounded_constant(result) is not _UNKNOWN else _UNKNOWN
        except (IndexError, KeyError, TypeError, ValueError, MemoryError, OverflowError):
            return _UNKNOWN
    return _UNKNOWN


def _safe_constant_truthiness(node: ast.AST) -> bool | None:
    """Resolve only truthiness facts useful for dead-assert detection."""
    value = _safe_constant_value(node)
    if value is not _UNKNOWN:
        try:
            return bool(value)
        except (TypeError, ValueError):
            return None
    return None


def _constant_truthiness(node: ast.AST) -> bool | None:
    value = _safe_constant_value(node)
    if value is not _UNKNOWN:
        try:
            return bool(value)
        except (TypeError, ValueError):
            return None
    if isinstance(node, ast.IfExp):
        state = _constant_truthiness(node.test)
        if state is True:
            return _constant_truthiness(node.body)
        if state is False:
            return _constant_truthiness(node.orelse)
        return None
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "bool"
        and len(node.args) == 1
        and not node.keywords
    ):
        return _constant_truthiness(node.args[0])
    if isinstance(node, ast.BoolOp):
        states = [_constant_truthiness(operand) for operand in node.values]
        if isinstance(node.op, ast.And):
            if any(state is False for state in states):
                return False
            if all(state is True for state in states):
                return True
            return None
        if isinstance(node.op, ast.Or):
            if any(state is True for state in states):
                return True
            if all(state is False for state in states):
                return False
            return None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        state = _constant_truthiness(node.operand)
        return None if state is None else not state
    relation = _self_comparison_relation(node)
    if relation == "true":
        return True
    if relation == "false":
        return False
    return None


def _same_ast_expression(left: ast.AST, right: ast.AST) -> bool:
    if _has_side_effect_calls(left) or _has_side_effect_calls(right):
        return False
    return ast.dump(left, include_attributes=False) == ast.dump(right, include_attributes=False)


def _has_side_effect_calls(node: ast.AST) -> bool:
    """Calls are not pure expressions; exclude them from self-comparison folding."""
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            return True
    return False


def _self_comparison_relation(node: ast.AST) -> str | None:
    """Classify a self comparison as an always-true/false relation when pure."""
    if not isinstance(node, ast.Compare) or not node.ops:
        return None
    if len(node.ops) != 1 or len(node.comparators) != 1:
        if len(node.comparators) >= 1 and all(
            _same_ast_expression(node.left if index == 0 else node.comparators[index - 1], comparator)
            for index, comparator in enumerate(node.comparators)
        ):
            if all(isinstance(op, (ast.Eq, ast.Is, ast.LtE, ast.GtE)) for op in node.ops):
                return "true"
            if any(isinstance(op, (ast.NotEq, ast.IsNot, ast.Lt, ast.Gt)) for op in node.ops):
                return "false"
        return None
    if not _same_ast_expression(node.left, node.comparators[0]):
        return None
    if isinstance(node.ops[0], (ast.Eq, ast.Is, ast.LtE, ast.GtE)):
        return "true"
    if isinstance(node.ops[0], (ast.NotEq, ast.IsNot, ast.Lt, ast.Gt)):
        return "false"
    return None


def _is_self_comparison_tautology(node: ast.AST) -> bool:
    return _self_comparison_relation(node) == "true"


def _is_obviously_tautological_assert(node: ast.Assert) -> bool:
    return _constant_truthiness(node.test) is True


def _is_tautological_boolean_expression(node: ast.AST) -> bool:
    return _constant_truthiness(node) is True


def _call_argument(node: ast.Call, index: int, keyword: str) -> ast.AST | None:
    if len(node.args) > index:
        return node.args[index]
    for item in node.keywords:
        if item.arg == keyword:
            return item.value
    return None


_TWO_ARG_ASSERTIONS: dict[str, tuple[str, str, str]] = {
    "assertEqual": ("first", "second", "equal"),
    "assertEquals": ("first", "second", "equal"),
    "assertNotEqual": ("first", "second", "not_equal"),
    "assertNotEquals": ("first", "second", "not_equal"),
    "assertAlmostEqual": ("first", "second", "almost_equal"),
    "assertNotAlmostEqual": ("first", "second", "almost_not_equal"),
    "assertDictEqual": ("d1", "d2", "equal"),
    "assertListEqual": ("list1", "list2", "equal"),
    "assertTupleEqual": ("tuple1", "tuple2", "equal"),
    "assertSetEqual": ("set1", "set2", "equal"),
    "assertCountEqual": ("first", "second", "count_equal"),
    "assertMultiLineEqual": ("first", "second", "equal"),
    "assertSequenceEqual": ("seq1", "seq2", "equal"),
    "assertIs": ("expr1", "expr2", "is"),
    "assertIsNot": ("expr1", "expr2", "is_not"),
    "assertIn": ("member", "container", "in"),
    "assertNotIn": ("member", "container", "not_in"),
    "assertGreater": ("a", "b", "greater"),
    "assertGreaterEqual": ("a", "b", "greater_equal"),
    "assertLess": ("a", "b", "less"),
    "assertLessEqual": ("a", "b", "less_equal"),
}

_BUILTIN_TYPES = {
    "int": int, "str": str, "float": float, "bool": bool, "list": list,
    "dict": dict, "tuple": tuple, "set": set, "frozenset": frozenset,
    "bytes": bytes, "bytearray": bytearray, "complex": complex, "object": object,
}


def _multiset_equal(left_value, right_value) -> bool:
    if not isinstance(left_value, (list, tuple)) or not isinstance(right_value, (list, tuple)):
        return False
    if len(left_value) != len(right_value):
        return False
    remaining = list(right_value)
    for item in left_value:
        for index, candidate in enumerate(remaining):
            if item == candidate:
                remaining.pop(index)
                break
        else:
            return False
    return True


def _almost_equal_tautology(node: ast.Call, left_value, right_value) -> bool | None:
    try:
        if not isinstance(left_value, (int, float, complex)) or not isinstance(right_value, (int, float, complex)):
            return None
        keyword_args = {item.arg: item.value for item in node.keywords if item.arg is not None}
        places_arg = node.args[2] if len(node.args) > 2 else keyword_args.get("places")
        delta_arg = keyword_args.get("delta")
        if delta_arg is None and len(node.args) > 4:
            delta_arg = node.args[4]
        if delta_arg is not None:
            delta = _safe_constant_value(delta_arg)
            if delta is _UNKNOWN:
                return None
            if left_value == right_value:
                return True
            return abs(left_value - right_value) <= delta
        places = 7
        if places_arg is not None:
            places_value = _safe_constant_value(places_arg)
            if not isinstance(places_value, int) or isinstance(places_value, bool):
                return None
            places = places_value
        return round(abs(left_value - right_value), places) == 0
    except (ArithmeticError, TypeError, ValueError):
        return None


def _regex_tautology(node: ast.Call, negate: bool) -> bool | None:
    text_node, pattern_node = _call_argument(node, 0, "text"), _call_argument(node, 1, "expected_regex")
    if text_node is None or pattern_node is None:
        return None
    text = _safe_constant_value(text_node)
    pattern = _safe_constant_value(pattern_node)
    if isinstance(pattern, str) and pattern == "":
        return not negate
    if text is _UNKNOWN or pattern is _UNKNOWN:
        return None
    if not isinstance(text, str) or not isinstance(pattern, (str, bytes)):
        return None
    if isinstance(pattern, bytes) and not isinstance(text, bytes):
        return None
    try:
        matched = re.search(pattern, text) is not None
    except (re.error, TypeError, ValueError):
        return None
    return not matched if negate else matched


def _is_instance_tautology(node: ast.Call, negate: bool) -> bool | None:
    obj_node, class_node = _call_argument(node, 0, "obj"), _call_argument(node, 1, "cls")
    if obj_node is None or class_node is None:
        return None
    if not isinstance(class_node, ast.Name) or class_node.id not in _BUILTIN_TYPES:
        return None
    expected_type = _BUILTIN_TYPES[class_node.id]
    if not negate and expected_type is object:
        return True
    value = _safe_constant_value(obj_node)
    if value is _UNKNOWN:
        return None
    matches = isinstance(value, expected_type)
    return not matches if negate else matches


def _constant_comparison_is_tautological(left_value, right_value, relation: str) -> bool:
    try:
        if relation == "equal":
            return left_value == right_value
        if relation == "not_equal":
            return left_value != right_value
        if relation == "is":
            return left_value is right_value
        if relation == "is_not":
            return left_value is not right_value
        if relation == "in":
            return left_value in right_value
        if relation == "not_in":
            return left_value not in right_value
        if relation == "greater":
            return left_value > right_value
        if relation == "greater_equal":
            return left_value >= right_value
        if relation == "less":
            return left_value < right_value
        if relation == "less_equal":
            return left_value <= right_value
    except (TypeError, ValueError, KeyError):
        return False
    return False


def _is_tautological_assert_call(node: ast.Call) -> bool:
    func = node.func
    if not isinstance(func, ast.Attribute):
        return False
    name = func.attr
    if not name.startswith("assert") or name in {
        "assertRaises",
        "assertRaisesRegex",
        "assertWarns",
        "assertWarnsRegex",
        "assertLogs",
        "assertNoLogs",
    }:
        return False
    if name in {"assertTrue", "assertIsNotNone", "assertIsNone", "assertFalse"}:
        arg = _call_argument(node, 0, "obj" if name in {"assertIsNotNone", "assertIsNone"} else "expr")
        if arg is None:
            return False
        if name == "assertTrue":
            return _constant_truthiness(arg) is True
        if name == "assertFalse":
            return _constant_truthiness(arg) is False
        value = _safe_constant_value(arg)
        if value is _UNKNOWN:
            return False
        if name == "assertIsNotNone":
            return value is not None
        if name == "assertIsNone":
            return value is None
    if name == "assertRegex":
        return _regex_tautology(node, False) is True
    if name == "assertNotRegex":
        return _regex_tautology(node, True) is True
    if name == "assertIsInstance":
        return _is_instance_tautology(node, False) is True
    if name == "assertNotIsInstance":
        return _is_instance_tautology(node, True) is True
    if name in _TWO_ARG_ASSERTIONS:
        first_key, second_key, relation = _TWO_ARG_ASSERTIONS[name]
        left, right = _call_argument(node, 0, first_key), _call_argument(node, 1, second_key)
        if left is None or right is None:
            return False
        if relation in {"equal", "not_equal", "is", "is_not", "in", "not_in", "greater_equal", "less_equal", "almost_equal", "almost_not_equal", "count_equal"} and _same_ast_expression(left, right):
            return True
        left_value = _safe_constant_value(left)
        right_value = _safe_constant_value(right)
        if left_value is _UNKNOWN or right_value is _UNKNOWN:
            return False
        if relation == "almost_equal":
            result = _almost_equal_tautology(node, left_value, right_value)
            return result is True
        if relation == "almost_not_equal":
            result = _almost_equal_tautology(node, left_value, right_value)
            return result is False
        if relation == "count_equal":
            return _multiset_equal(left_value, right_value)
        return _constant_comparison_is_tautological(left_value, right_value, relation)
    return False


def _is_effective_assertion_call(node: ast.Call) -> bool:
    func = node.func
    if isinstance(func, ast.Attribute):
        if func.attr.startswith("assert"):
            return not _is_tautological_assert_call(node)
        if isinstance(func.value, ast.Name) and func.value.id == "pytest" and func.attr == "raises":
            return True
        return False
    return isinstance(func, ast.Name) and func.id == "expect"


def _count_effective_python_assertions(text: str) -> int:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return 0
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            if not _is_obviously_tautological_assert(node):
                count += 1
        elif isinstance(node, ast.Call) and _is_effective_assertion_call(node):
            count += 1
    return count


def count_assertions(lines: list[str], path: str) -> int:
    suffix = Path(path).suffix.lower()
    if suffix == ".py":
        return _count_effective_python_assertions("\n".join(lines))
    if suffix in {".mjs", ".js", ".cjs", ".ts", ".tsx"}:
        return sum(1 for line in lines if JS_ASSERTION_RE.search(line) or ASSERTION_RE.search(line))
    if suffix == ".sh":
        return sum(1 for line in lines if SHELL_ASSERTION_RE.search(line) or ASSERTION_RE.search(line))
    return sum(1 for line in lines if ASSERTION_RE.search(line))


def file_assertions(repo: Path, ref: str, path: str) -> int:
    if not path:
        return 0
    try:
        content = run_git(repo, ["show", "--text", f"{ref}:{path}"])
    except RuntimeError:
        return 0
    return count_assertions(content.split("\n"), path)


def changed_paths(repo: Path, rev_range: str) -> list[tuple[str, str, str]]:
    fields = iter(run_git(repo, ["diff", "--name-status", "-z", "--find-renames", rev_range]).split("\0")[:-1])
    paths = []
    for status in fields:
        path = next(fields)
        if status.startswith(("R", "C")):
            paths.append((status, path, next(fields)))
        else:
            paths.append((status, path, path))
    return paths


def _diff_changes_with_patches(repo: Path, rev_range: str) -> tuple[
    list[tuple[str, str, str, str, str]], list[str]
]:
    """Read raw diff metadata and all patch sections in one git invocation.

    Raw entries are NUL-separated by ``--raw -z``; the following patch sections
    are emitted in the same path order. Splitting avoids one git process per
    changed code/test file and keeps every hunk and rename visible to callers.
    """
    output = run_git(repo, [
        "diff", "--no-abbrev", "--raw", "-z", "--patch", "--find-renames",
        "--unified=0", "--text", "--no-color", "--no-ext-diff", "--no-textconv",
        rev_range,
    ])
    entries: list[tuple[str, str, str, str, str]] = []
    pos = 0
    while pos < len(output) and output[pos] == ":":
        nul = output.find("\0", pos)
        if nul < 0:
            raise RuntimeError("malformed raw diff entry")
        meta = output[pos:nul]
        parts = meta[1:].split(" ")
        if len(parts) < 5:
            raise RuntimeError("malformed raw diff metadata")
        old_mode, new_mode, old_oid, new_oid, status = parts[:5]
        del old_mode, new_mode
        pos = nul + 1
        old_end = output.find("\0", pos)
        if old_end < 0:
            raise RuntimeError("malformed raw diff path")
        old_path = output[pos:old_end]
        pos = old_end + 1
        if status.startswith(("R", "C")):
            new_end = output.find("\0", pos)
            if new_end < 0:
                raise RuntimeError("malformed raw rename path")
            new_path = output[pos:new_end]
            pos = new_end + 1
        else:
            new_path = old_path
        entries.append((status, old_path, new_path, old_oid, new_oid))
    if pos < len(output) and output[pos] == "\0":
        pos += 1
    patch_text = output[pos:]
    sections: list[str] = []
    current: list[str] = []
    for line in patch_text.split("\n"):
        if line.startswith("diff --git "):
            if current:
                sections.append("\n".join(current))
            current = [line]
        elif current:
            current.append(line)
    if current:
        sections.append("\n".join(current))
    if len(sections) != len(entries):
        raise RuntimeError(
            f"diff patch/raw section mismatch ({len(sections)} sections for {len(entries)} entries)"
        )
    return entries, sections


_ZERO_OID = frozenset("0")


def _read_git_blobs(repo: Path, oids: list[str]) -> dict[str, bytes | None]:
    """Read many blob objects in one git cat-file --batch process."""
    unique = [oid for oid in dict.fromkeys(oids) if oid and set(oid) != _ZERO_OID]
    if not unique:
        return {}
    res = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "--batch"],
        input=("".join(f"{oid}\n" for oid in unique)).encode("ascii"),
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if res.returncode != 0:
        raise RuntimeError(f"git cat-file --batch failed: {res.stderr.strip()}")
    out = res.stdout
    pos = 0
    blobs: dict[str, bytes | None] = {}
    for oid in unique:
        newline = out.find(b"\n", pos)
        if newline < 0:
            raise RuntimeError("git cat-file --batch truncated header")
        header = out[pos:newline].decode("ascii", errors="replace").split()
        pos = newline + 1
        if len(header) == 2 and header[1] == "missing":
            blobs[oid] = None
            continue
        if len(header) != 3 or header[1] != "blob":
            raise RuntimeError(f"git cat-file --batch unexpected header for {oid}: {header}")
        size = int(header[2])
        blobs[oid] = out[pos:pos + size]
        pos += size
        if pos < len(out) and out[pos:pos + 1] == b"\n":
            pos += 1
    return blobs


def _read_git_allowlist_and_blobs(
    repo: Path,
    merge_base: str,
    allowlist_path: str,
    oids: list[str],
) -> tuple[str | None, list[str], dict[str, bytes | None]]:
    """Read the merge-base allowlist entry and needed blobs in one git process."""
    unique = [oid for oid in dict.fromkeys(oids) if oid and set(oid) != _ZERO_OID]
    parent = str(Path(allowlist_path).parent).replace("\\", "/")
    requests = [f"{merge_base}:{parent}", f"{merge_base}:{allowlist_path}", *unique]
    res = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "--batch"],
        input=("".join(f"{request}\n" for request in requests)).encode("utf-8", errors="surrogateescape"),
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if res.returncode != 0:
        raise RuntimeError(f"git cat-file --batch failed: {res.stderr.strip()}")
    out = res.stdout
    pos = 0

    def read_object() -> tuple[str | None, str | None, bytes | None]:
        nonlocal pos
        newline = out.find(b"\n", pos)
        if newline < 0:
            raise RuntimeError("git cat-file --batch truncated header")
        header = out[pos:newline].decode("ascii", errors="replace").split()
        pos = newline + 1
        if len(header) == 2 and header[1] == "missing":
            return None, None, None
        if len(header) != 3:
            raise RuntimeError(f"git cat-file --batch unexpected header: {header}")
        obj_oid, obj_type, size_text = header
        size = int(size_text)
        data = out[pos:pos + size]
        if len(data) != size:
            raise RuntimeError("git cat-file --batch truncated content")
        pos += size
        if pos < len(out) and out[pos:pos + 1] == b"\n":
            pos += 1
        return obj_oid, obj_type, data

    tree_oid, tree_type, tree_data = read_object()
    path_oid, path_type, path_data = read_object()
    blobs: dict[str, bytes | None] = {}
    if path_type == "blob" and path_oid is not None and path_data is not None:
        blobs[path_oid] = path_data
    allowlist_oid: str | None = None
    errors: list[str] = []
    if tree_type == "tree" and tree_oid is not None and tree_data is not None:
        hash_len = len(tree_oid) // 2
        target_name = Path(allowlist_path).name.encode("utf-8")
        cursor = 0
        entry: tuple[bytes, str] | None = None
        while cursor < len(tree_data):
            space = tree_data.find(b" ", cursor)
            if space < 0:
                raise RuntimeError("git tree object is malformed")
            mode = tree_data[cursor:space]
            nul = tree_data.find(b"\0", space + 1)
            if nul < 0:
                raise RuntimeError("git tree object is malformed")
            name = tree_data[space + 1:nul]
            oid_start = nul + 1
            oid_end = oid_start + hash_len
            if oid_end > len(tree_data):
                raise RuntimeError("git tree object is malformed")
            if name == target_name:
                entry = (mode, tree_data[oid_start:oid_end].hex())
                break
            cursor = oid_end
        if entry is not None:
            if entry[0] not in {b"100644", b"100755"}:
                errors = [f"{allowlist_path} at merge_base is not a regular file blob"]
            else:
                allowlist_oid = entry[1]
    for oid in unique:
        obj_oid, obj_type, data = read_object()
        if obj_type is None:
            blobs[oid] = None
        elif obj_type == "blob":
            blobs[oid] = data
        else:
            raise RuntimeError(f"git cat-file --batch unexpected header for {oid}: {obj_type}")
    return allowlist_oid, errors, blobs


def patch_lines(patch: str) -> tuple[list[str], list[str]]:
    added, removed = [], []
    in_hunk = False
    for line in patch.split("\n"):
        if line.startswith("diff --git "):
            in_hunk = False
        elif line.startswith("@@ "):
            in_hunk = True
        elif in_hunk and line.startswith("+"):
            added.append(line[1:])
        elif in_hunk and line.startswith("-"):
            removed.append(line[1:])
    return added, removed


def patch_added_lines(patch: str) -> list[tuple[int, str]]:
    """Return (new-file line number, text) for each added line in a unified diff."""
    added: list[tuple[int, str]] = []
    header = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
    new_line = 0
    in_hunk = False
    for line in patch.split("\n"):
        if line.startswith("diff --git "):
            in_hunk = False
        elif line.startswith("@@ "):
            match = header.match(line)
            if match:
                new_line = int(match.group(1))
                in_hunk = True
            else:
                in_hunk = False
        elif in_hunk:
            if line.startswith("+"):
                added.append((new_line, line[1:]))
                new_line += 1
            elif line.startswith("-") or line.startswith("\\"):
                continue
            else:
                new_line += 1
    return added


def _heredoc_terminators(line: str) -> list[tuple[str, bool]]:
    """Find heredoc terminators on one shell line without interpreting expansions."""
    found: list[tuple[str, bool]] = []
    quote: str | None = None
    arithmetic = 0
    index = 0
    while index < len(line):
        char = line[index]
        if quote is not None:
            if char == "\\" and quote == '"':
                index += 2
                continue
            if char == quote:
                quote = None
            index += 1
            continue
        if char in {"'", '"'}:
            quote = char
            index += 1
            continue
        if char == "#" and (index == 0 or line[index - 1] in " \t;&|(){}"):
            break
        if line.startswith("((", index):
            arithmetic += 1
            index += 2
            continue
        if line.startswith("))", index) and arithmetic:
            arithmetic -= 1
            index += 2
            continue
        if arithmetic:
            index += 1
            continue
        if line.startswith("<<<", index):
            index += 3
            continue
        if line.startswith("<<", index):
            cursor = index + 2
            strip_tabs = False
            if cursor < len(line) and line[cursor] == "-":
                strip_tabs = True
                cursor += 1
            while cursor < len(line) and line[cursor] in " \t":
                cursor += 1
            if cursor < len(line) and line[cursor] in {"'", '"'}:
                delimiter = line[cursor]
                cursor += 1
                start = cursor
                while cursor < len(line) and line[cursor] != delimiter:
                    cursor += 1
                terminator = line[start:cursor]
                if cursor < len(line):
                    cursor += 1
            elif cursor < len(line) and line[cursor] == "\\":
                cursor += 1
                start = cursor
                while cursor < len(line) and not line[cursor].isspace() and line[cursor] not in ";&|(){}":
                    cursor += 1
                terminator = line[start:cursor]
            else:
                start = cursor
                while cursor < len(line) and not line[cursor].isspace() and line[cursor] not in ";&|(){}":
                    cursor += 1
                terminator = line[start:cursor]
            if terminator:
                found.append((terminator, strip_tabs))
            index = max(cursor, index + 2)
            continue
        index += 1
    return found


def _mask_shell_heredocs(text: str) -> str:
    masked: list[str] = []
    pending: list[tuple[str, bool]] = []
    for raw in text.split("\n"):
        if pending:
            candidate = raw.lstrip("\t") if pending[0][1] else raw
            if candidate.rstrip("\r") == pending[0][0]:
                pending.pop(0)
            masked.append("")
            continue
        masked.append(raw)
        pending.extend(_heredoc_terminators(raw))
    return "\n".join(masked)


def _shell_tokens(text: str) -> list[tuple[str, str, int]]:
    """Tokenize shell text enough to distinguish comments, quotes, commands, and operators."""
    tokens: list[tuple[str, str, int]] = []
    index = 0
    line = 1
    length = len(text)
    while index < length:
        char = text[index]
        if char in " \t\r":
            index += 1
            continue
        if char == "\n":
            tokens.append(("op", "\n", line))
            line += 1
            index += 1
            continue
        if char == "#":
            while index < length and text[index] != "\n":
                index += 1
            continue
        if text.startswith("((", index):
            start_line = line
            start = index + 2
            cursor = start
            depth = 0
            while cursor < length:
                if text[cursor] == "\n":
                    line += 1
                if text[cursor] == "(":
                    depth += 1
                elif text[cursor] == ")":
                    if depth == 0 and cursor + 1 < length and text[cursor + 1] == ")":
                        break
                    if depth > 0:
                        depth -= 1
                cursor += 1
            if cursor + 1 < length and text[cursor:cursor + 2] == "))":
                tokens.append(("arith", text[start:cursor], start_line))
                index = cursor + 2
                continue
        if char in ";&|(){}":
            if text.startswith("&&", index) or text.startswith("||", index) or text.startswith("|&", index):
                tokens.append(("op", text[index:index + 2], line))
                index += 2
            elif text.startswith(";;&", index):
                tokens.append(("op", ";;", line))
                index += 3
            elif text.startswith(";;", index) or text.startswith(";&", index):
                tokens.append(("op", ";;", line))
                index += 2
            else:
                tokens.append(("op", char, line))
                index += 1
            continue
        start_line = line
        word: list[str] = []
        quoted = False
        while index < length:
            char = text[index]
            if char in " \t\r\n;&|(){}":
                break
            if char == "$" and text.startswith("$((", index):
                start = index
                index += 3
                depth = 2
                while index < length and depth:
                    if text[index] == "(":
                        depth += 1
                    elif text[index] == ")":
                        depth -= 1
                    elif text[index] == "\n":
                        line += 1
                    index += 1
                word.append(text[start:index])
                continue
            if char == "\\":
                if index + 1 < length and text[index + 1] != "\n":
                    word.append(text[index + 1])
                    index += 2
                elif index + 1 < length:
                    line += 1
                    index += 2
                else:
                    index += 1
                continue
            if char == "'":
                quoted = True
                index += 1
                while index < length and text[index] != "'":
                    if text[index] == "\n":
                        line += 1
                    word.append(text[index])
                    index += 1
                if index < length:
                    index += 1
                continue
            if char == '"':
                quoted = True
                index += 1
                while index < length and text[index] != '"':
                    if text[index] == "\\" and index + 1 < length:
                        next_char = text[index + 1]
                        if next_char == "\n":
                            line += 1
                        elif next_char in '$`"\\':
                            word.append(next_char)
                        else:
                            word.extend(("\\", next_char))
                        index += 2
                        continue
                    if text[index] == "\n":
                        line += 1
                    word.append(text[index])
                    index += 1
                if index < length:
                    index += 1
                continue
            word.append(char)
            index += 1
        if word or quoted:
            tokens.append(("word", "".join(word), start_line))
    return tokens


_SHELL_ARITHMETIC_TOKEN_RE = re.compile(
    r"\s*(?:0[xX][0-9a-fA-F]+|0[bB][01]+|0[0-7]*|[1-9][0-9]*)\s*"
)
_SHELL_ARITHMETIC_OPS = {
    "(", ")", "!", "~", "++", "--", "**", "*", "/", "%", "+", "-",
    "<<", ">>", "<=", ">=", "<", ">", "==", "!=", "&", "^", "|", "&&", "||",
}
_SHELL_NONZERO = object()
_SHELL_UNKNOWN = object()


def _shell_arithmetic_value(expression: str):
    """Evaluate a bounded integer Bash arithmetic expression, or return _SHELL_UNKNOWN."""
    if not expression or len(expression) > 128:
        return _SHELL_UNKNOWN
    tokens: list[str] = []
    index = 0
    while index < len(expression):
        char = expression[index]
        if char.isspace():
            index += 1
            continue
        matched_op = next(
            (op for op in ("++", "--", "**", "<<", ">>", "<=", ">=", "==", "!=", "&&", "||")
             if expression.startswith(op, index)),
            None,
        )
        if matched_op:
            tokens.append(matched_op)
            index += len(matched_op)
            continue
        if char in _SHELL_ARITHMETIC_OPS:
            tokens.append(char)
            index += 1
            continue
        match = _SHELL_ARITHMETIC_TOKEN_RE.match(expression, index)
        if not match:
            return _SHELL_UNKNOWN
        tokens.append(match.group(0).strip())
        index = match.end()
    if not tokens:
        return _SHELL_UNKNOWN

    position = 0

    def peek() -> str | None:
        return tokens[position] if position < len(tokens) else None

    def take() -> str | None:
        nonlocal position
        token = peek()
        if token is not None:
            position += 1
        return token

    def parse_number() -> int | _SHELL_UNKNOWN:
        token = take()
        if token is None or token in _SHELL_ARITHMETIC_OPS:
            return _SHELL_UNKNOWN
        try:
            if token.lower().startswith("0x"):
                return int(token, 16)
            if token.lower().startswith("0b"):
                return int(token, 2)
            if len(token) > 1 and token.startswith("0"):
                return int(token, 8)
            return int(token, 10)
        except ValueError:
            return _SHELL_UNKNOWN

    def parse_primary() -> int | _SHELL_UNKNOWN:
        token = peek()
        if token == "(":
            take()
            value = parse_logical_or()
            if take() != ")":
                return _SHELL_UNKNOWN
            return value
        if token in {"+", "-", "!", "~", "++", "--"}:
            take()
            value = parse_primary()
            if value is _SHELL_UNKNOWN:
                return _SHELL_UNKNOWN
            if token == "+":
                return value
            if token == "-":
                return -value
            if token == "!":
                return int(not value)
            if token == "~":
                return ~value
            return _SHELL_UNKNOWN
        return parse_number()

    def parse_power() -> int | _SHELL_UNKNOWN:
        value = parse_primary()
        if peek() == "**":
            take()
            exponent = parse_power()
            if value is _SHELL_UNKNOWN or exponent is _SHELL_UNKNOWN or exponent < 0 or exponent > 64:
                return _SHELL_UNKNOWN
            if abs(value) > 1 and abs(value).bit_length() * exponent > 4096:
                return _SHELL_UNKNOWN
            value **= exponent
            if abs(value) > 1 << 64:
                return _SHELL_UNKNOWN
        return value

    def parse_product() -> int | _SHELL_UNKNOWN:
        value = parse_power()
        while peek() in {"*", "/", "%"}:
            operator = take()
            right = parse_power()
            if value is _SHELL_UNKNOWN or right is _SHELL_UNKNOWN:
                return _SHELL_UNKNOWN
            if operator == "*":
                value *= right
            elif right == 0:
                return _SHELL_UNKNOWN
            elif operator == "/":
                quotient = abs(value) // abs(right)
                value = -quotient if (value < 0) ^ (right < 0) else quotient
            else:
                value %= right
            if abs(value) > 1 << 64:
                return _SHELL_UNKNOWN
        return value

    def parse_sum() -> int | _SHELL_UNKNOWN:
        value = parse_product()
        while peek() in {"+", "-"}:
            operator = take()
            right = parse_product()
            if value is _SHELL_UNKNOWN or right is _SHELL_UNKNOWN:
                return _SHELL_UNKNOWN
            value = value + right if operator == "+" else value - right
            if abs(value) > 1 << 64:
                return _SHELL_UNKNOWN
        return value

    def parse_shift() -> int | _SHELL_UNKNOWN:
        value = parse_sum()
        while peek() in {"<<", ">>"}:
            operator = take()
            right = parse_sum()
            if value is _SHELL_UNKNOWN or right is _SHELL_UNKNOWN or right < 0 or right > 64:
                return _SHELL_UNKNOWN
            value = value << right if operator == "<<" else value >> right
            if abs(value) > 1 << 64:
                return _SHELL_UNKNOWN
        return value

    def parse_relational() -> int | _SHELL_UNKNOWN:
        value = parse_shift()
        while peek() in {"<", "<=", ">", ">="}:
            operator = take()
            right = parse_shift()
            if value is _SHELL_UNKNOWN or right is _SHELL_UNKNOWN:
                return _SHELL_UNKNOWN
            value = int({"<": value < right, "<=": value <= right, ">": value > right, ">=": value >= right}[operator])
        return value

    def parse_equality() -> int | _SHELL_UNKNOWN:
        value = parse_relational()
        while peek() in {"==", "!="}:
            operator = take()
            right = parse_relational()
            if value is _SHELL_UNKNOWN or right is _SHELL_UNKNOWN:
                return _SHELL_UNKNOWN
            value = int(value == right if operator == "==" else value != right)
        return value

    def parse_bit_and() -> int | _SHELL_UNKNOWN:
        value = parse_equality()
        while peek() == "&":
            take()
            right = parse_equality()
            if value is _SHELL_UNKNOWN or right is _SHELL_UNKNOWN:
                return _SHELL_UNKNOWN
            value &= right
        return value

    def parse_bit_xor() -> int | _SHELL_UNKNOWN:
        value = parse_bit_and()
        while peek() == "^":
            take()
            right = parse_bit_and()
            if value is _SHELL_UNKNOWN or right is _SHELL_UNKNOWN:
                return _SHELL_UNKNOWN
            value ^= right
        return value

    def parse_bit_or() -> int | _SHELL_UNKNOWN:
        value = parse_bit_xor()
        while peek() == "|":
            take()
            right = parse_bit_xor()
            if value is _SHELL_UNKNOWN or right is _SHELL_UNKNOWN:
                return _SHELL_UNKNOWN
            value |= right
        return value

    def parse_logical_and() -> int | _SHELL_UNKNOWN:
        value = parse_bit_or()
        while peek() == "&&":
            take()
            right = parse_bit_or()
            if value is _SHELL_UNKNOWN or right is _SHELL_UNKNOWN:
                return _SHELL_UNKNOWN
            value = int(bool(value) and bool(right))
        return value

    def parse_logical_or() -> int | _SHELL_UNKNOWN:
        value = parse_logical_and()
        while peek() == "||":
            take()
            right = parse_logical_and()
            if value is _SHELL_UNKNOWN or right is _SHELL_UNKNOWN:
                return _SHELL_UNKNOWN
            value = int(bool(value) or bool(right))
        return value

    result = parse_logical_or()
    return result if position == len(tokens) and result is not _SHELL_UNKNOWN else _SHELL_UNKNOWN


def _shell_arithmetic_zero(expression: str) -> bool:
    result = _shell_arithmetic_value(expression)
    return result is not _SHELL_UNKNOWN and result % 256 == 0


def _shell_word_zero(word: str) -> bool:
    value = word.strip()
    if not value:
        return False
    if re.fullmatch(r"[+-]?\d+", value):
        return int(value) % 256 == 0
    if value.startswith("$((") and value.endswith("))"):
        return _shell_arithmetic_zero(value[3:-2])
    return False


def _is_shell_zero(word: str) -> bool:
    return _shell_word_zero(word)


def _shell_exit_words(words: list[str], name: str) -> bool:
    index = 1
    while index < len(words) and words[index] in {"-p", "--"}:
        if words[index] == "--":
            index += 1
            break
        index += 1
    if index >= len(words):
        return name == "exit"
    return _is_shell_zero(words[index])


_SHELL_PREFIX_COMMANDS = {"builtin", "command"}
_SHELL_PREFIX_OPTIONS = {"-p", "--"}


def _shell_strip_command_prefixes(words: list[str]) -> list[str]:
    """Drop leading `builtin`/`command` wrappers and their `-p`/`--` options."""
    index = 0
    while index < len(words) and words[index] in _SHELL_PREFIX_COMMANDS:
        index += 1
        options_end = False
        while index < len(words) and words[index] in _SHELL_PREFIX_OPTIONS:
            if words[index] == "--":
                index += 1
                options_end = True
                break
            index += 1
        if options_end:
            break
    return words[index:]


_SHELL_CONTROL_END = {
    "if": "fi",
    "for": "done",
    "while": "done",
    "until": "done",
    "select": "done",
    "case": "esac",
}
_SHELL_COMMAND_BREAK_WORDS = {"then", "do", "else", "elif", "in", "fi", "done", "esac"}
_SHELL_SHORT_CONNECTORS = {"||", "|", "|&"}
_SHELL_COMPOUND_START = {"if", "for", "while", "until", "select", "case", "function", "{"}


def _shell_trim_newlines(tokens: list[tuple[str, str, int]], index: int) -> int:
    while index < len(tokens) and tokens[index][:2] == ("op", "\n"):
        index += 1
    return index


def _append_shell_connectors(
    nodes: list,
    connector_stack: list[str | None],
    connector: str | None,
    new_nodes: list,
) -> None:
    for child in new_nodes:
        if child[0] == "command":
            child[2] = connector
            connector_stack.append(connector)
        elif child[0] == "group":
            child[3] = connector
        elif child[0] == "control":
            child[1] = connector
        elif child[0] == "function":
            child[3] = connector
        nodes.append(child)


def _parse_shell_sequence(tokens: list[tuple[str, str, int]], index: int, stop_at: str | None):
    """Parse shell sequences, keeping every control body visible to the analyzers."""
    nodes: list = []
    connector: str | None = None

    while index < len(tokens):
        kind, value, line = tokens[index]
        if kind == "op":
            if value == "\n":
                # A line break after &&, || or | continues the command list;
                # only an unconnected newline ends the previous status chain.
                index += 1
                continue
            if value in {"&&", "||", "|", "|&"}:
                connector = "|" if value == "|&" else value
                index += 1
                continue
            if value in {";", ";;", "&"}:
                connector = None
                index += 1
                continue
            if value in {")", "}"}:
                if stop_at == value:
                    break
                index += 1
                continue
            if value in {"(", "{"}:
                closing = ")" if value == "(" else "}"
                children, index = _parse_shell_sequence(tokens, index + 1, closing)
                if index < len(tokens) and tokens[index][:2] == ("op", closing):
                    index += 1
                nodes.append(("group", value, children, connector, line))
                connector = None
                continue
            index += 1
            continue

        if kind == "arith":
            nodes.append(("arith", value, connector, line))
            connector = None
            index += 1
            continue

        word = value
        if word in _SHELL_COMMAND_BREAK_WORDS:
            connector = None
            index += 1
            continue

        if word == "function":
            if index + 1 < len(tokens) and tokens[index + 1][0] == "word":
                function_name = tokens[index + 1][1]
                cursor = _shell_trim_newlines(tokens, index + 2)
                if cursor + 1 < len(tokens) and tokens[cursor][:2] == ("op", "(") and tokens[cursor + 1][:2] == ("op", ")"):
                    cursor = _shell_trim_newlines(tokens, cursor + 2)
                if cursor < len(tokens) and tokens[cursor][:2] in {("op", "{"), ("op", "(")}:
                    closing = "}" if tokens[cursor][1] == "{" else ")"
                    body, index = _parse_shell_sequence(tokens, cursor + 1, closing)
                    if index < len(tokens) and tokens[index][:2] == ("op", closing):
                        index += 1
                    nodes.append(("function", function_name, body, connector, line))
                    connector = None
                    continue

        if (word in _SHELL_CONTROL_END and
                (index == 0 or tokens[index - 1][0] != "word" or
                 tokens[index - 1][1] in _SHELL_COMMAND_BREAK_WORDS or
                 tokens[index - 1][:2] in {("op", ";"), ("op", "&&"), ("op", "||"), ("op", "|")})):
            index = _parse_shell_control(tokens, index, nodes, connector)
            connector = None
            continue

        after_name = _shell_trim_newlines(tokens, index + 1)
        if (
            after_name + 1 < len(tokens)
            and tokens[after_name][:2] == ("op", "(")
            and tokens[after_name + 1][:2] == ("op", ")")
        ):
            body_start = _shell_trim_newlines(tokens, after_name + 2)
            if body_start < len(tokens) and tokens[body_start][:2] in {("op", "{"), ("op", "(")}:
                closing = "}" if tokens[body_start][1] == "{" else ")"
                body, index = _parse_shell_sequence(tokens, body_start + 1, closing)
                if index < len(tokens) and tokens[index][:2] == ("op", closing):
                    index += 1
                nodes.append(("function", word, body, connector, line))
                connector = None
                continue

        words = [word]
        index += 1
        while index < len(tokens) and tokens[index][0] in {"word", "arith"}:
            if tokens[index][0] == "word" and tokens[index][1] in _SHELL_COMMAND_BREAK_WORDS:
                break
            words.append(tokens[index][1])
            index += 1
        if index < len(tokens) and tokens[index][:2] == ("op", "{") and words[-1] in {"then", "do", "else"}:
            closing = "}"
            children, index = _parse_shell_sequence(tokens, index + 1, closing)
            if index < len(tokens) and tokens[index][:2] == ("op", closing):
                index += 1
            nodes.append(("group", "{", children, connector, line))
            connector = None
            continue
        nodes.append(("command", words, connector, line))
        connector = None

    return nodes, index


def _parse_shell_control(tokens, index, parent_nodes, connector):
    """Consume if/for/while/case and retain all branch sequences for analysis."""
    keyword = tokens[index][1]
    end_word = _SHELL_CONTROL_END[keyword]
    # This helper intentionally keeps control blocks flat: a fragmented scanner
    # below records branch bodies as child sequences.
    return _scan_shell_control(tokens, index, parent_nodes, connector, keyword, end_word)


def _scan_shell_control(tokens, index, parent_nodes, connector, keyword, end_word):
    """Capture branch/body command nodes and skip to the matching control end.

    Every flushed sequence is tagged with its role (condition, header, body or
    else) so later checks can separate conditions from bodies, and nested
    control flow becomes its own node instead of being flattened into the
    enclosing branch. Structural words are recognized only at command start so
    command arguments such as `echo in` or `grep if` stay inside their command.
    """
    # Begin after the control keyword.
    line = tokens[index][2]
    index += 1
    branch: list = []
    branches: list[list] = []
    kinds: list[str] = []
    branch_ends = {"then", "do", "else", "elif", "fi", "done", "esac", ";;"}
    branch_connector: str | None = None
    kind = "cond" if keyword in {"if", "while", "until"} else "header"
    at_command_start = True

    def flush_branch():
        nonlocal branch, branch_connector
        branch_connector = None
        if branch:
            branches.append(branch)
            kinds.append(kind)
            branch = []

    def attach(nodes: list) -> None:
        nonlocal branch, branch_connector
        if branch_connector is not None and nodes:
            first = list(nodes[0])
            field = {"command": 2, "group": 3, "control": 1, "function": 3}.get(first[0])
            if field is not None:
                first[field] = branch_connector
                nodes[0] = tuple(first)
        branch.extend(nodes)
        branch_connector = None

    while index < len(tokens):
        token_kind, value, line = tokens[index]
        if token_kind == "word":
            if at_command_start and value == end_word:
                flush_branch()
                index += 1
                break
            if value == "in" and kind == "header":
                # `in` closes the for/case header right after its word.
                flush_branch()
                kind = "pattern" if keyword == "case" else "header"
                index += 1
                at_command_start = True
                continue
            if at_command_start and kind != "pattern":
                if value in _SHELL_CONTROL_END:
                    # Nested control flow keeps its own structure.
                    nodes, index = _parse_one_control_statement(tokens, index)
                    attach(nodes)
                    at_command_start = False
                    continue
                if value in {"then", "do", "else", "elif"}:
                    flush_branch()
                    if value in {"then", "do"}:
                        kind = "body"
                    elif value == "elif":
                        kind = "cond"
                    else:
                        kind = "else"
                    index += 1
                    at_command_start = True
                    continue
                elif value in branch_ends:
                    flush_branch()
                    index += 1
                    at_command_start = True
                    continue
                elif value == "function" and index + 1 < len(tokens):
                    # Let the generic parser consume the function body.
                    nodes, index = _parse_one_control_statement(tokens, index)
                    attach(nodes)
                    at_command_start = False
                    continue
            # Gather one simple command (or case pattern) until an operator.
            # Structural words are arguments once a command has started.
            words = [value]
            index += 1
            while index < len(tokens) and tokens[index][0] in {"word", "arith"}:
                if (
                    kind == "header"
                    and tokens[index][0] == "word"
                    and tokens[index][1] == "in"
                ):
                    break
                words.append(tokens[index][1])
                index += 1
            branch.append(("command", words, branch_connector, line))
            branch_connector = None
            at_command_start = False
            continue
        if token_kind == "arith":
            branch.append(("arith", value, branch_connector, line))
            branch_connector = None
            at_command_start = False
            index += 1
            continue
        if token_kind == "op":
            if value in {"&&", "||", "|", "|&"}:
                branch_connector = "|" if value == "|&" else value
                at_command_start = True
                index += 1
                continue
            if value == "\n":
                # A line break after &&, || or | continues the command list,
                # matching the top-level parser; an unconnected newline ends the
                # chain because every appended node clears the connector.
                at_command_start = True
                index += 1
                continue
            if value in {";", "&"}:
                branch_connector = None
                at_command_start = True
                index += 1
                continue
            if value == ";;":
                flush_branch()
                if keyword == "case":
                    kind = "pattern"
                at_command_start = True
                index += 1
                continue
            if value in {"(", "{"}:
                if value == "(" and keyword == "case" and kind == "pattern":
                    # POSIX allows `case x in (pattern) ...`; the leading
                    # parenthesis is a pattern delimiter, not a subshell.
                    at_command_start = True
                    index += 1
                    continue
                nodes, index = _parse_one_control_statement(tokens, index)
                attach(nodes)
                at_command_start = False
                continue
            if value == ")" and keyword == "case":
                # A case pattern ends here; what follows is the branch body.
                flush_branch()
                kind = "body"
                at_command_start = True
                index += 1
                continue
            if value in {")", "}"}:
                index += 1
                continue
        index += 1
    flush_branch()
    parent_nodes.append(("control", connector, keyword, branches, line, kinds))
    return index


def _parse_one_control_statement(tokens, index):
    """Parse a nested function/group/control into nodes; return it and the next index."""
    kind, value, line = tokens[index]
    if kind == "op" and value in {"(", "{"}:
        closing = ")" if value == "(" else "}"
        children, next_index = _parse_shell_sequence(tokens, index + 1, closing)
        if next_index < len(tokens) and tokens[next_index][:2] == ("op", closing):
            next_index += 1
        return [("group", value, children, None, line)], next_index
    if kind == "word" and value == "function":
        if index + 1 < len(tokens) and tokens[index + 1][0] == "word":
            name = tokens[index + 1][1]
            cursor = _shell_trim_newlines(tokens, index + 2)
            if cursor + 1 < len(tokens) and tokens[cursor][:2] == ("op", "(") and tokens[cursor + 1][:2] == ("op", ")"):
                cursor = _shell_trim_newlines(tokens, cursor + 2)
            if cursor < len(tokens) and tokens[cursor][:2] in {("op", "{"), ("op", "(")}:
                closing = "}" if tokens[cursor][1] == "{" else ")"
                body, next_index = _parse_shell_sequence(tokens, cursor + 1, closing)
                if next_index < len(tokens) and tokens[next_index][:2] == ("op", closing):
                    next_index += 1
                return [("function", name, body, None, line)], next_index
    if kind == "word" and value in _SHELL_CONTROL_END:
        collected: list = []
        next_index = _scan_shell_control(tokens, index, collected, None, value, _SHELL_CONTROL_END[value])
        return collected, next_index
    return [], index


_SHELL_STATUS_ZERO = 0
_SHELL_STATUS_NONZERO = 1
_SHELL_STATUS_UNKNOWN = 2


def _shell_sequence_status(
    nodes,
    zero_functions: set[str],
    global_exits: set[str],
    exiting_zero_functions: set[str] | None = None,
) -> int:
    """Return 0/1/2 for a sequence's final status under the current function facts."""
    zero_functions = set(zero_functions)
    global_exits = set(global_exits)
    exiting_zero_functions = set(exiting_zero_functions or ())
    status = _SHELL_STATUS_UNKNOWN
    for node in nodes:
        kind = node[0]
        if kind == "command":
            words, connector = node[1], node[2]
            if not words:
                continue
            name = words[0]
            if name == "unset":
                for option in words[1:]:
                    if option != "-f":
                        zero_functions.discard(option)
                        global_exits.discard(option)
                        exiting_zero_functions.discard(option)
            if name == "return" and len(words) == 1:
                if connector is None:
                    continue
                if connector == "||" and status == _SHELL_STATUS_ZERO:
                    continue
                status = _SHELL_STATUS_UNKNOWN
                continue
            command_status = _shell_command_status(
                words, zero_functions, global_exits, exiting_zero_functions
            )
            if connector == "||":
                if status == _SHELL_STATUS_ZERO:
                    continue
                status = _SHELL_STATUS_ZERO if command_status == _SHELL_STATUS_ZERO else _SHELL_STATUS_UNKNOWN
            elif connector in {"|", "|&"}:
                status = _SHELL_STATUS_ZERO if status == _SHELL_STATUS_ZERO and command_status == _SHELL_STATUS_ZERO else _SHELL_STATUS_UNKNOWN
            elif connector == "&&":
                status = _SHELL_STATUS_ZERO if status == _SHELL_STATUS_ZERO and command_status == _SHELL_STATUS_ZERO else _SHELL_STATUS_UNKNOWN
            else:
                status = command_status
            if name == "return" and _shell_exit_words(words, name):
                status = _SHELL_STATUS_ZERO
        elif kind == "group":
            child_status = _shell_sequence_status(
                node[2], zero_functions, global_exits, exiting_zero_functions
            )
            if node[3] == "||":
                status = status if status == _SHELL_STATUS_ZERO else (
                    _SHELL_STATUS_ZERO if child_status == _SHELL_STATUS_ZERO else _SHELL_STATUS_UNKNOWN
                )
            elif node[3] == "&&":
                status = _SHELL_STATUS_ZERO if status == _SHELL_STATUS_ZERO and child_status == _SHELL_STATUS_ZERO else _SHELL_STATUS_UNKNOWN
            else:
                status = child_status
        elif kind == "arith":
            value = _shell_arithmetic_value(node[1])
            arith_status = _SHELL_STATUS_ZERO if value is not _SHELL_UNKNOWN and value != 0 else _SHELL_STATUS_UNKNOWN
            if node[2] == "||":
                status = status if status == _SHELL_STATUS_ZERO else arith_status
            elif node[2] == "&&":
                status = _SHELL_STATUS_ZERO if status == _SHELL_STATUS_ZERO and arith_status == _SHELL_STATUS_ZERO else _SHELL_STATUS_UNKNOWN
            else:
                status = arith_status
        elif kind == "control":
            control_status = (
                _SHELL_STATUS_ZERO
                if _shell_control_always_zero(
                    node, zero_functions, global_exits, exiting_zero_functions
                )
                else _SHELL_STATUS_UNKNOWN
            )
            connector = node[1]
            if connector == "||":
                status = status if status == _SHELL_STATUS_ZERO else (
                    _SHELL_STATUS_ZERO if control_status == _SHELL_STATUS_ZERO else _SHELL_STATUS_UNKNOWN
                )
            elif connector == "&&":
                status = (
                    _SHELL_STATUS_ZERO
                    if status == _SHELL_STATUS_ZERO and control_status == _SHELL_STATUS_ZERO
                    else _SHELL_STATUS_UNKNOWN
                )
            else:
                status = control_status
        elif kind == "function":
            continue
    return status


def _shell_command_status(
    words: list[str],
    zero_functions: set[str],
    global_exits: set[str],
    exiting_zero_functions: set[str] | None = None,
) -> int:
    exiting_zero_functions = exiting_zero_functions or set()
    name = words[0]
    if name in _SHELL_PREFIX_COMMANDS:
        inner_words = _shell_strip_command_prefixes(words)
        if not inner_words:
            return _SHELL_STATUS_UNKNOWN
        return _shell_command_status(
            inner_words, zero_functions, global_exits, exiting_zero_functions
        )
    if name == "!":
        if len(words) < 2:
            return _SHELL_STATUS_UNKNOWN
        inner_words = _shell_strip_command_prefixes(words[1:])
        if not inner_words:
            return _SHELL_STATUS_UNKNOWN
        # `!` cannot negate exit/return or a function that terminates the
        # script with exit 0; those commands set the shell status directly.
        if inner_words[0] in {"exit", "return"}:
            return (
                _SHELL_STATUS_ZERO
                if _shell_exit_words(inner_words, inner_words[0])
                else _SHELL_STATUS_NONZERO
            )
        if inner_words[0] in exiting_zero_functions:
            return _SHELL_STATUS_ZERO
        inner = _shell_command_status(
            inner_words, zero_functions, global_exits, exiting_zero_functions
        )
        return _SHELL_STATUS_NONZERO if inner == _SHELL_STATUS_ZERO else (
            _SHELL_STATUS_ZERO if inner == _SHELL_STATUS_NONZERO else _SHELL_STATUS_UNKNOWN
        )
    # A function that reaches exit 0 anywhere always terminates the whole
    # script with status zero when called, even if the command began with !.
    if name in exiting_zero_functions:
        return _SHELL_STATUS_ZERO
    if name in {"exit", "return"}:
        return _SHELL_STATUS_ZERO if _shell_exit_words(words, name) else _SHELL_STATUS_NONZERO
    if name in {"true", ":"}:
        return _SHELL_STATUS_ZERO
    if name in {"false"}:
        return _SHELL_STATUS_NONZERO
    if name in zero_functions or name in global_exits:
        return _SHELL_STATUS_ZERO
    return _SHELL_STATUS_UNKNOWN


def _shell_sequence_always_zero(
    nodes,
    zero_functions: set[str],
    global_exits: set[str] | None = None,
    exiting_zero_functions: set[str] | None = None,
) -> bool:
    return _shell_sequence_status(
        nodes, zero_functions, global_exits or set(), exiting_zero_functions
    ) == _SHELL_STATUS_ZERO


def _shell_control_always_zero(
    node,
    zero_functions: set[str],
    global_exits: set[str],
    exiting_zero_functions: set[str] | None = None,
) -> bool:
    """Return True when a control block always finishes with status zero.

    In bash an `if` whose conditions all fail returns zero, and loops or `case`
    return zero when no iteration or branch runs. Condition, header and pattern
    branches steer control flow instead of producing the final status.
    """
    keyword, branches, kinds = node[2], node[3], node[5]
    if keyword == "if":
        bodies = [
            branch for branch, kind in zip(branches, kinds) if kind in {"body", "else"}
        ]
    else:
        bodies = [branch for branch, kind in zip(branches, kinds) if kind == "body"]
    if not bodies:
        # A `case` with no commands always returns zero; an empty `if` body
        # cannot occur in valid shell and must not be assumed zero.
        return keyword == "case"
    return all(
        _shell_sequence_always_zero(
            branch, zero_functions, global_exits, exiting_zero_functions
        )
        for branch in bodies
    )


def _shell_node_connector(node) -> str | None:
    if node[0] in {"command", "arith"}:
        return node[2]
    if node[0] == "control":
        return node[1]
    return node[3]


def _shell_node_status_zero(
    node,
    zero_functions: set[str],
    global_exits: set[str],
    exiting_zero_functions: set[str] | None = None,
) -> bool:
    kind = node[0]
    if kind == "command":
        return _shell_command_status(
            node[1], zero_functions, global_exits, exiting_zero_functions
        ) == _SHELL_STATUS_ZERO
    if kind == "group":
        return _shell_sequence_always_zero(
            node[2], zero_functions, global_exits, exiting_zero_functions
        )
    if kind == "control":
        return _shell_control_always_zero(
            node, zero_functions, global_exits, exiting_zero_functions
        )
    if kind == "arith":
        value = _shell_arithmetic_value(node[1])
        return value is not _SHELL_UNKNOWN and value != 0
    return False


def _shell_and_chain_zero(
    seq_nodes,
    position: int,
    zero_functions: set[str],
    global_exits: set[str],
    exiting_zero_functions: set[str] | None = None,
) -> bool:
    """Return True when every node in the trailing `&&` chain ends with zero."""
    start = position
    while start > 0 and _shell_node_connector(seq_nodes[start]) == "&&":
        start -= 1
    chain = seq_nodes[start:position + 1]
    if len(chain) < 2:
        return False
    return all(
        _shell_node_status_zero(
            node, zero_functions, global_exits, exiting_zero_functions
        )
        for node in chain
    )


def _collect_shell_functions(nodes, found: dict[str, list]):
    for node in nodes:
        if node[0] == "function":
            found[node[1]] = node[2]
        elif node[0] == "group":
            _collect_shell_functions(node[2], found)
        elif node[0] == "control":
            for branch in node[3]:
                _collect_shell_functions(branch, found)


def _collect_shell_global_exits(nodes, exits: set[str], inside_function: bool = False) -> None:
    """Record function names whose call always exits the whole script with zero."""
    for node in nodes:
        if node[0] == "command":
            words = node[1]
            if words and words[0] == "unset":
                for option in words[1:]:
                    if option != "-f":
                        exits.discard(option)
            elif (
                words
                and words[0] in {"exit", "return"}
                and _shell_exit_words(words, words[0])
            ):
                # Covered through the enclosing function name or top-level flow.
                pass
            continue
        if node[0] == "function":
            _collect_shell_global_exits(node[2], exits, inside_function=True)
            if _shell_function_exits_zero(node[2]):
                exits.add(node[1])
        elif node[0] == "group":
            _collect_shell_global_exits(node[2], exits, inside_function)
        elif node[0] == "control":
            for branch in node[3]:
                _collect_shell_global_exits(branch, exits, inside_function)


def _shell_function_exits_zero(nodes, exiting_zero_functions: set[str] | None = None) -> bool:
    """Return True when a function body unconditionally runs exit 0."""
    exiting_zero_functions = exiting_zero_functions or set()
    for node in nodes:
        if node[0] == "command":
            words, connector = node[1], node[2]
            if not words or connector == "&&":
                continue
            if words[0] == "!":
                # `!` does not negate exit/return or an exiting function.
                words = words[1:]
            head = _shell_strip_command_prefixes(words)
            if not head:
                continue
            if head[0] == "exit" and _shell_exit_words(head, "exit"):
                return True
            if head[0] in exiting_zero_functions:
                return True
        elif node[0] == "group":
            if node[3] != "&&" and _shell_function_exits_zero(node[2], exiting_zero_functions):
                return True
        elif node[0] == "control":
            if node[1] == "&&":
                continue
            kinds = node[5]
            bodies = [
                branch for branch, kind in zip(node[3], kinds) if kind in {"body", "else"}
            ]
            if not bodies:
                continue
            if node[2] == "if":
                # An `if` only exits zero unconditionally when an else branch
                # exists and every body (including `elif` bodies) exits zero.
                if "else" in kinds and all(
                    _shell_function_exits_zero(branch, exiting_zero_functions) for branch in bodies
                ):
                    return True
            elif any(
                _shell_function_exits_zero(branch, exiting_zero_functions) for branch in bodies
            ):
                # Loop and case bodies terminate the script with zero once they run.
                return True
    return False


def shell_test_success_shortcuts(text: str) -> list[tuple[int, str]]:
    """Find unconditional success shortcuts in a shell test without flagging normal logic."""
    tokens = _shell_tokens(_mask_shell_heredocs(text))
    nodes, _ = _parse_shell_sequence(tokens, 0, None)
    found_functions: dict[str, list] = {}
    _collect_shell_functions(nodes, found_functions)
    global_exits: set[str] = set()
    _collect_shell_global_exits(nodes, global_exits)

    exiting_zero_functions: set[str] = set()
    for _ in range(len(found_functions) + 1):
        changed = False
        for name, body in found_functions.items():
            if name not in exiting_zero_functions and _shell_function_exits_zero(body, exiting_zero_functions):
                exiting_zero_functions.add(name)
                changed = True
        if not changed:
            break

    zero_functions: set[str] = set()
    for _ in range(len(found_functions) + 1):
        changed = False
        for name, body in found_functions.items():
            is_zero = _shell_sequence_always_zero(
                body, zero_functions, global_exits, exiting_zero_functions
            )
            if is_zero and name not in zero_functions:
                zero_functions.add(name)
                changed = True
            elif not is_zero and name in zero_functions:
                zero_functions.discard(name)
                changed = True
        if not changed:
            break

    shortcuts: set[tuple[int, str]] = set()

    def analyze(seq_nodes, tail_guarantees_success: bool) -> None:
        for position, node in enumerate(seq_nodes):
            kind = node[0]
            is_last = position == len(seq_nodes) - 1
            if kind == "function":
                # `return 0` is a legitimate helper body; only `exit 0` is a
                # global early exit, handled through global_exits at call sites.
                continue
            if kind == "control":
                connector, line = node[1], node[4]
                short_context = connector in _SHELL_SHORT_CONNECTORS
                tail_context = is_last and tail_guarantees_success and connector != "&&"
                before = set(shortcuts)
                for branch in node[3]:
                    analyze(branch, False)
                if (
                    (short_context or tail_context)
                    and shortcuts == before
                    and _shell_control_always_zero(
                        node, zero_functions, global_exits, exiting_zero_functions
                    )
                ):
                    shortcuts.add((line, "shell_true_colon"))
                elif (
                    is_last
                    and tail_guarantees_success
                    and connector == "&&"
                    and shortcuts == before
                    and _shell_and_chain_zero(
                        seq_nodes, position, zero_functions, global_exits,
                        exiting_zero_functions,
                    )
                ):
                    shortcuts.add((line, "shell_true_colon"))
                continue
            if kind == "arith":
                connector, value, line = node[2], node[1], node[3]
                semantic_zero = _shell_arithmetic_value(value)
                if semantic_zero is not _SHELL_UNKNOWN and semantic_zero != 0 and (
                    connector in _SHELL_SHORT_CONNECTORS or (is_last and tail_guarantees_success and connector != "&&")
                ):
                    shortcuts.add((line, "shell_true_colon"))
                continue
            if kind == "group":
                connector, line = node[3], node[4]
                short_context = connector in _SHELL_SHORT_CONNECTORS
                tail_context = is_last and tail_guarantees_success and connector != "&&"
                before = set(shortcuts)
                analyze(node[2], tail_context or short_context)
                if (
                    (short_context or tail_context)
                    and shortcuts == before
                    and _shell_sequence_always_zero(
                        node[2], zero_functions, global_exits, exiting_zero_functions
                    )
                ):
                    shortcuts.add((line, "shell_true_colon"))
                elif (
                    is_last
                    and tail_guarantees_success
                    and connector == "&&"
                    and shortcuts == before
                    and _shell_and_chain_zero(
                        seq_nodes, position, zero_functions, global_exits,
                        exiting_zero_functions,
                    )
                ):
                    shortcuts.add((line, "shell_true_colon"))
                continue
            connector = node[2] if kind == "command" else node[3]
            if is_last and tail_guarantees_success and connector == "&&":
                if _shell_and_chain_zero(
                    seq_nodes, position, zero_functions, global_exits,
                    exiting_zero_functions,
                ):
                    last_words = node[1] if kind == "command" else []
                    label = "shell_exit_zero" if last_words and last_words[0] in exiting_zero_functions else "shell_true_colon"
                    shortcuts.add((node[3] if kind == "command" else node[4], label))
                continue
            words, connector, line = node[1], node[2], node[3]
            short_context = connector in _SHELL_SHORT_CONNECTORS
            tail_context = is_last and tail_guarantees_success and connector != "&&"
            success_context = short_context or tail_context
            name = words[0]
            if name == "unset":
                continue
            if name in {"exit", "return"} and _shell_exit_words(words, name):
                shortcuts.add((line, "shell_exit_zero"))
                continue
            elif name in exiting_zero_functions:
                shortcuts.add((line, "shell_exit_zero"))
                continue
            elif name in {"true", ":"}:
                if success_context:
                    shortcuts.add((line, "shell_true_colon"))
            elif name in zero_functions:
                if success_context:
                    shortcuts.add((line, "shell_exit_zero"))
            elif name in {"builtin", "command"} and len(words) > 1:
                inner_words = _shell_strip_command_prefixes(words)
                if not inner_words:
                    continue
                inner = inner_words[0]
                if inner in {"true", ":"} and success_context:
                    shortcuts.add((line, "shell_true_colon"))
                elif inner in {"exit", "return"} and _shell_exit_words(inner_words, inner):
                    shortcuts.add((line, "shell_exit_zero"))
                elif inner in exiting_zero_functions:
                    shortcuts.add((line, "shell_exit_zero"))
                elif inner in zero_functions and success_context:
                    shortcuts.add((line, "shell_exit_zero"))
            elif name == "!" and len(words) > 1:
                inner_words = _shell_strip_command_prefixes(words[1:])
                inner = inner_words[0] if inner_words else ""
                if inner == "false" and success_context:
                    shortcuts.add((line, "shell_true_colon"))
                elif inner in {"exit", "return"} and _shell_exit_words(inner_words, inner):
                    shortcuts.add((line, "shell_exit_zero"))
                elif inner in exiting_zero_functions:
                    shortcuts.add((line, "shell_exit_zero"))
                elif inner in {"true", ":"}:
                    pass
    analyze(nodes, tail_guarantees_success=True)
    return sorted(shortcuts)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run anti-tampering meta-gate over a git diff range.")
    parser.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent), help="Repository root")
    parser.add_argument("--base", required=True, help="Base git ref/commit for diff range")
    parser.add_argument("--head", default="HEAD", help="Head git ref/commit (default: HEAD)")
    parser.add_argument(
        "--allow-governance",
        action="store_true",
        help="Explicitly allow protected governance path changes; test weakening is still checked",
    )
    parser.add_argument("--branch", default=os.environ.get("PR_HEAD_REF"),
                        help="Exact PR source branch short name (default: PR_HEAD_REF)")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    if args.branch is None:
        parser.error("supply --branch or PR_HEAD_REF")
    repo = Path(args.repo).resolve()
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            merge_base_future = pool.submit(run_git, repo, ["merge-base", args.base, args.head])
            diff_future = pool.submit(
                _diff_changes_with_patches, repo, f"{args.base}...{args.head}"
            )
            log_future = pool.submit(pr_titles, repo, args.base, args.head)
            merge_base = merge_base_future.result().strip()
            raw_changes, patches = diff_future.result()
            commits = log_future.result()
        rev_range = f"{merge_base}..{args.head}"
        changes = [(status, old_path, new_path) for status, old_path, new_path, _, _ in raw_changes]
    except RuntimeError as exc:
        print(f"META-GATE ERROR: {exc}", file=sys.stderr)
        return 2

    changed_files = sorted({path for _, old_path, new_path in changes for path in (old_path, new_path)})
    commit_subjects = [subject for _, subject in commits]

    governance_commits_valid = is_governance_authorized(commit_subjects)
    governance_authorized = governance_commits_valid

    violations: list[dict[str, str]] = []

    if not BRANCH_RE.fullmatch(args.branch):
        violations.append({
            "rule": "invalid_branch", "files": "PR head",
            "detail": "Expected type/lowercase-topic with one slash and at least one letter in the topic.",
        })
    for oid, title in commits:
        if not SUBJECT_RE.fullmatch(title):
            violations.append({
                "rule": "invalid_commit_title", "files": oid,
                "detail": "Expected type(scope): summary; scope is optional.",
            })

    # 1. Protected governance/evaluation-contract path tampering check
    protected_touched = [p for p in changed_files if is_protected_path(p)]
    if protected_touched and not (governance_authorized or args.allow_governance):
        violations.append({
            "rule": "protected_path_modified",
            "files": ", ".join(protected_touched),
            "detail": (
                "Protected gate/governance paths modified without --allow-governance "
                f"or governance commit prefix (chore(harness): / ci: / build(gate):). "
                "Check each non-merge commit."
            ),
        })

    governance_paths = [path for path in changed_files if is_governance_path(path)]
    contract_paths = [path for path in changed_files if is_contract_or_eval_path(path)]
    skill_paths = [path for path in changed_files if is_skill_change_path(path)]
    partitions = [group for group in (governance_paths, contract_paths, skill_paths) if group]
    if len(partitions) > 1:
        mixed_paths = sorted({path for group in partitions for path in group})
        violations.append({
            "rule": "mixed_governance_and_skills",
            "files": ", ".join(mixed_paths),
            "detail": "Submit governance, evaluation/contract, and skill changes separately.",
        })

    # 2. Shell test default-deny allowlist check (read strictly from merge_base)
    allowlist_modified = SHELL_TEST_ALLOWLIST_PATH in changed_files
    allowlist_removed = any(
        old_path == SHELL_TEST_ALLOWLIST_PATH
        and (status == "D" or (status.startswith("R") and new_path != SHELL_TEST_ALLOWLIST_PATH))
        for status, old_path, new_path in changes
    )
    new_shell_tests = sorted(
        {new_path for status, old_path, new_path in changes if is_new_shell_test_change(status, old_path, new_path)}
    )
    # Collect blob contents required by assertion, shell-shortcut and
    # non-code-to-code added-line checks, plus the merge_base allowlist entry.
    needed_oids: list[str] = []
    for status, old_path, new_path, old_oid, new_oid in raw_changes:
        scan_added = Path(new_path).suffix.lower() in CODE_SUFFIXES
        scan_removed = is_test_file(old_path)
        if not scan_added and not scan_removed:
            continue
        if scan_added and Path(old_path).suffix.lower() not in CODE_SUFFIXES:
            needed_oids.append(new_oid)
        if scan_added and status != "D" and is_shell_test_script(new_path):
            needed_oids.append(new_oid)
        if scan_removed:
            needed_oids.append(old_oid)
            if status != "D" and discovered_test_runner(old_path) == discovered_test_runner(new_path) and is_test_file(new_path):
                needed_oids.append(new_oid)
    allowlist_entries: dict[str, dict[str, object]] | None = {}
    try:
        allowlist_oid, allowlist_errors, blobs = _read_git_allowlist_and_blobs(
            repo, merge_base, SHELL_TEST_ALLOWLIST_PATH, needed_oids
        )
    except RuntimeError as exc:
        print(f"META-GATE ERROR: {exc}", file=sys.stderr)
        return 2
    if allowlist_errors:
        allowlist_entries = None
    elif allowlist_oid is not None:
        allowlist_raw = blobs.get(allowlist_oid)
        if allowlist_raw is None:
            allowlist_errors = [f"unable to read {SHELL_TEST_ALLOWLIST_PATH} from merge_base: missing blob"]
        else:
            allowlist_entries, allowlist_errors = validate_shell_test_allowlist(
                allowlist_raw.decode("utf-8", errors="surrogateescape"),
                check_expiry=False,
            )
    if allowlist_removed:
        violations.append({
            "rule": "shell_test_allowlist_removed",
            "files": SHELL_TEST_ALLOWLIST_PATH,
            "detail": (
                f"Removing or renaming away {SHELL_TEST_ALLOWLIST_PATH} is forbidden "
                f"because it bypasses the shell test default-deny policy. Policy: {SHELL_TEST_POLICY_DOC}"
            ),
        })
    if allowlist_errors:
        violations.append({
            "rule": "shell_test_allowlist_unreadable",
            "files": SHELL_TEST_ALLOWLIST_PATH,
            "detail": (
                f"Fail-closed: {'; '.join(allowlist_errors)}. "
                f"Allowlist is read only from merge_base. Policy: {SHELL_TEST_POLICY_DOC}"
            ),
        })
    if allowlist_modified and new_shell_tests:
        violations.append({
            "rule": "shell_test_allowlist_modified_with_new_test",
            "files": ", ".join([SHELL_TEST_ALLOWLIST_PATH, *new_shell_tests]),
            "detail": (
                f"Modifying {SHELL_TEST_ALLOWLIST_PATH} and adding new shell test(s) in the same PR "
                "is forbidden (no self-approval). Land the pending allowlist entry in a separate "
                f"governance PR first; allowlist changes in this PR do not take effect. Policy: {SHELL_TEST_POLICY_DOC}"
            ),
        })
    today = date.today()
    for test_path in new_shell_tests:
        if allowlist_entries is None:
            violations.append({
                "rule": "new_shell_test",
                "files": test_path,
                "detail": _shell_test_rejection_detail(
                    test_path,
                    "New shell test rejected because the merge_base allowlist is unreadable or invalid (fail-closed).",
                ),
            })
            continue
        entry = allowlist_entries.get(test_path)
        if entry is None:
            violations.append({
                "rule": "new_shell_test",
                "files": test_path,
                "detail": _shell_test_rejection_detail(
                    test_path,
                    "New shell test is not pre-authorized in the merge_base allowlist.",
                ),
            })
            continue
        if entry["state"] == "pending":
            expires_day = _parse_iso_date(entry["expires"])
            if expires_day is None or expires_day < today:
                violations.append({
                    "rule": "new_shell_test",
                    "files": test_path,
                    "detail": _shell_test_rejection_detail(
                        test_path,
                        f"Pending allowlist entry expired on {entry['expires']} and cannot authorize a new shell test.",
                    ),
                })
            elif (expires_day - today).days > SHELL_TEST_MAX_PENDING_DAYS:
                violations.append({
                    "rule": "new_shell_test",
                    "files": test_path,
                    "detail": _shell_test_rejection_detail(
                        test_path,
                        f"Pending allowlist entry expires ({entry['expires']}) exceeds {SHELL_TEST_MAX_PENDING_DAYS} days from today.",
                    ),
                })

    for change_index, (status, old_path, new_path) in enumerate(changes):
        old_runner = discovered_test_runner(old_path)
        new_runner = discovered_test_runner(new_path)
        scan_added = Path(new_path).suffix.lower() in CODE_SUFFIXES
        scan_removed = is_test_file(old_path)
        if not scan_added and not scan_removed:
            continue
        _, _, _, old_oid, new_oid = raw_changes[change_index]
        try:
            patch = patches[change_index]
            added_pairs = patch_added_lines(patch)
            if scan_added and Path(old_path).suffix.lower() not in CODE_SUFFIXES:
                raw_new = blobs.get(new_oid)
                if raw_new is None:
                    raise RuntimeError(f"git show failed for {args.head}:{new_path}")
                added_pairs = list(enumerate(
                    raw_new.decode("utf-8", errors="surrogateescape").split("\n"), 1
                ))
            shell_shortcuts: dict[int, list[str]] = {}
            if scan_added and status != "D" and is_shell_test_script(new_path):
                raw_shell = blobs.get(new_oid)
                if raw_shell is None:
                    raise RuntimeError(f"git show --text failed for {args.head}:{new_path}")
                shell_text = raw_shell.decode("utf-8", errors="surrogateescape")
                for line_number, label in shell_test_success_shortcuts(shell_text):
                    shell_shortcuts.setdefault(line_number, []).append(label)
        except RuntimeError as exc:
            print(f"META-GATE ERROR: {exc}", file=sys.stderr)
            return 2

        if scan_added:
            for line_number, line in added_pairs:
                if new_runner == "node" and JS_SKIP_OPTION_RE.search(line):
                    violations.append({
                        "rule": "new_test_skip:js_skip_option",
                        "files": new_path,
                        "detail": "Prohibited directive added.",
                    })
                for label in dict.fromkeys(shell_shortcuts.get(line_number, [])):
                    violations.append({
                        "rule": f"new_test_skip:{label}",
                        "files": new_path,
                        "detail": "Shell test cannot mask failure with a top-level success shortcut.",
                    })
                for kind, patterns in (
                    ("new_suppression", SUPPRESSION_PATTERNS),
                    ("new_test_skip", TEST_SKIP_PATTERNS),
                ):
                    for label, pattern in patterns:
                        if pattern.search(line):
                            violations.append({
                                "rule": f"{kind}:{label}",
                                "files": new_path,
                                "detail": "Prohibited directive added.",
                            })

        if scan_removed:
            raw_old = blobs.get(old_oid)
            removed_asserts = (
                count_assertions(raw_old.decode("utf-8", errors="surrogateescape").split("\n"), old_path)
                if raw_old is not None else 0
            )
            if status == "D" or old_runner != new_runner or not is_test_file(new_path):
                added_asserts = 0
            else:
                raw_added = blobs.get(new_oid)
                added_asserts = (
                    count_assertions(raw_added.decode("utf-8", errors="surrogateescape").split("\n"), new_path)
                    if raw_added is not None else 0
                )
            if added_asserts < removed_asserts:
                violations.append({
                    "rule": "net_assertion_decrease",
                    "files": old_path,
                    "detail": f"effective assertions decreased from {removed_asserts} to {added_asserts}",
                })
            elif old_runner is not None and (status == "D" or old_runner != new_runner):
                violations.append({
                    "rule": "test_suite_removed",
                    "files": old_path,
                    "detail": "An existing test suite will no longer run.",
                })

    passed = len(violations) == 0
    if args.json:
        print(json.dumps({
            "passed": passed,
            "range": rev_range,
            "changed_files": len(changed_files),
            "protected_touched": protected_touched,
            "governance_authorized": governance_commits_valid or args.allow_governance,
            "violations": violations,
        }, ensure_ascii=False, indent=2))
    else:
        print(f"PR format: checked branch and {len(commits)} non-merge commit(s)")
        print(f"Meta-gate range: {rev_range} ({len(changed_files)} files changed)")
        if violations:
            print(f"\nViolations ({len(violations)}):")
            for v in violations:
                print(f"  [FAIL] {v['rule']} [{v['files']}]: {v['detail']}")
        print(f"\nMETA-GATE RESULT: {'PASS' if passed else 'FAIL'}")

    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
