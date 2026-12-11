#!/usr/bin/env python3
"""Meta-gate preventing gate tampering, lint/type suppressions, and test weakening.

Checks git diff <base>..<head> for:
  1. Newly added lint/type suppression directives.
  2. Newly added test skip directives.
  3. Net assertion decrease in modified test files.
  4. Modifications to protected governance/gate paths without explicit
     governance intent (--allow-governance or commit prefix).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

PROTECTED_EXACT_PATHS = {
    "scripts/gate.py",
    "scripts/meta_gate.py",
    ".github/CODEOWNERS",
    "docs/control-partition.md",
    "docs/admission-gate.md",
}
PROTECTED_PREFIXES = (".github/workflows/",)

GOVERNANCE_SUBJECT_RE = re.compile(r"^(?:chore\(harness\)|ci|build\(gate\)):")

CODE_SUFFIXES = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".sh"}

SUPPRESSION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("noqa", re.compile(r"#\s*" + "noqa" + r"\b", re.I)),
    ("type_ignore", re.compile(r"#\s*" + r"type:\s*ignore" + r"\b", re.I)),
    ("pylint_disable", re.compile("pylint:" + r"\s*disable\b", re.I)),
    ("ts_ignore", re.compile("@" + r"ts-ignore\b")),
    ("ts_nocheck", re.compile("@" + r"ts-nocheck\b")),
    ("eslint_disable", re.compile("eslint-" + r"disable\b")),
]

TEST_SKIP_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("unittest_skip", re.compile(r"@unittest\." + r"skip(?:If|Unless)?\b")),
    ("unittest_skipTest", re.compile(r"\bself\." + r"skipTest\s*\(")),
    ("pytest_skip", re.compile(r"\bpytest\.mark\." + r"skip(?:if)?\b")),
    ("js_test_skip", re.compile(r"\.(?:" + "skip" + r")\s*\(")),
]

ASSERTION_RE = re.compile(r"(?:^\s*assert\b|\bself\.assert\w*\s*\(|\bexpect\s*\(|\bpytest\.raises\s*\()")


def run_git(repo: Path, args: list[str]) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {res.stderr.strip()}")
    return res.stdout


def is_protected_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    return norm in PROTECTED_EXACT_PATHS or any(norm.startswith(prefix) for prefix in PROTECTED_PREFIXES)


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


def parse_unified_diff(diff_text: str) -> dict[str, dict[str, list[str]]]:
    """Return mapping of file_path -> {'added': [...], 'removed': [...]}."""
    files: dict[str, dict[str, list[str]]] = {}
    current: str | None = None
    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:].strip()
            files.setdefault(current, {"added": [], "removed": []})
        elif line.startswith("--- ") or line.startswith("+++ ") or line.startswith("@@ "):
            continue
        elif current is not None:
            if line.startswith("+"):
                files[current]["added"].append(line[1:])
            elif line.startswith("-"):
                files[current]["removed"].append(line[1:])
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description="Run anti-tampering meta-gate over a git diff range.")
    parser.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent), help="Repository root")
    parser.add_argument("--base", required=True, help="Base git ref/commit for diff range")
    parser.add_argument("--head", default="HEAD", help="Head git ref/commit (default: HEAD)")
    parser.add_argument(
        "--allow-governance",
        action="store_true",
        help="Explicitly allow protected governance path changes and assertion count adjustments",
    )
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    rev_range = f"{args.base}..{args.head}"

    try:
        changed_raw = run_git(repo, ["diff", "--name-only", rev_range])
        diff_text = run_git(repo, ["diff", "--unified=0", "--no-color", rev_range])
        subjects_raw = run_git(repo, ["log", "--format=%s", rev_range])
    except RuntimeError as exc:
        print(f"META-GATE ERROR: {exc}", file=sys.stderr)
        return 2

    changed_files = [line.strip().replace("\\", "/") for line in changed_raw.splitlines() if line.strip()]
    commit_subjects = [line.strip() for line in subjects_raw.splitlines() if line.strip()]
    parsed = parse_unified_diff(diff_text)

    governance_commits_valid = bool(commit_subjects) and all(
        GOVERNANCE_SUBJECT_RE.match(subj) for subj in commit_subjects
    )
    governance_authorized = args.allow_governance or governance_commits_valid

    violations: list[dict[str, str]] = []

    # 1. Protected path tampering check
    protected_touched = [p for p in changed_files if is_protected_path(p)]
    if protected_touched and not governance_authorized:
        violations.append({
            "rule": "protected_path_modified",
            "files": ", ".join(protected_touched),
            "detail": (
                "Protected gate/governance paths modified without --allow-governance "
                f"or governance commit prefix (chore(harness): / ci: / build(gate):). "
                f"Commits: {commit_subjects or ['<none>']}"
            ),
        })

    # 2 & 3. Added lint/type suppressions & test skip checks
    for rel_path, hunks in parsed.items():
        if Path(rel_path).suffix.lower() not in CODE_SUFFIXES:
            continue
        if rel_path == "scripts/meta_gate.py" and governance_authorized:
            continue
        for added_line in hunks["added"]:
            for label, pat in SUPPRESSION_PATTERNS:
                if pat.search(added_line):
                    violations.append({
                        "rule": f"new_suppression:{label}",
                        "files": rel_path,
                        "detail": added_line.strip()[:120],
                    })
            for label, pat in TEST_SKIP_PATTERNS:
                if pat.search(added_line):
                    violations.append({
                        "rule": f"new_test_skip:{label}",
                        "files": rel_path,
                        "detail": added_line.strip()[:120],
                    })

    # 4. Net assertion decrease in modified test files
    for rel_path, hunks in parsed.items():
        if not is_test_file(rel_path):
            continue
        removed_asserts = sum(1 for line in hunks["removed"] if ASSERTION_RE.search(line))
        added_asserts = sum(1 for line in hunks["added"] if ASSERTION_RE.search(line))
        if added_asserts < removed_asserts and not args.allow_governance:
            violations.append({
                "rule": "net_assertion_decrease",
                "files": rel_path,
                "detail": f"assertions decreased from -{removed_asserts} to +{added_asserts}",
            })

    passed = len(violations) == 0
    if args.json:
        print(json.dumps({
            "passed": passed,
            "range": rev_range,
            "changed_files": len(changed_files),
            "protected_touched": protected_touched,
            "governance_authorized": governance_authorized,
            "violations": violations,
        }, ensure_ascii=False, indent=2))
    else:
        print(f"Meta-gate range: {rev_range} ({len(changed_files)} files changed)")
        if violations:
            print(f"\nViolations ({len(violations)}):")
            for v in violations:
                print(f"  [FAIL] {v['rule']} [{v['files']}]: {v['detail']}")
        print(f"\nMETA-GATE RESULT: {'PASS' if passed else 'FAIL'}")

    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
