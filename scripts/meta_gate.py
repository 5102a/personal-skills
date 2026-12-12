#!/usr/bin/env python3
"""Meta-gate preventing gate tampering, lint/type suppressions, and test weakening.

Checks the changes from the merge base to <head> for:
  1. Newly added lint/type suppression directives.
  2. Newly added test skip directives.
  3. Net assertion decrease in modified test files.
  4. Modifications to protected governance/gate paths without explicit
     governance intent (--allow-governance or commit prefix).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

PROTECTED_EXACT_PATHS = {
    "scripts/gate.py",
    "scripts/meta_gate.py",
    "scripts/install.sh",
    "skills/meta/custom-skill-creator/scripts/validate_skill.py",
    "LICENSE",
    "SECURITY.md",
    ".github/CODEOWNERS",
    "docs/control-partition.md",
    "docs/admission-gate.md",
}
PROTECTED_PREFIXES = (".github/workflows/", "tests/")

CHANGE_TYPE = r"(?:feat|fix|docs|refactor|test|chore|ci|build|perf|style|revert)"
BRANCH_RE = re.compile(rf"{CHANGE_TYPE}/(?=[a-z0-9-]*[a-z])[a-z0-9]+(?:-[a-z0-9]+)*")
SUBJECT_RE = re.compile(rf"{CHANGE_TYPE}(?:\((?!\s*\))[^()\r\n]+\))?!?: \S.*")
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


def count_assertions(lines: list[str], path: str) -> int:
    extra_pattern = {
        ".mjs": JS_ASSERTION_RE,
        ".sh": SHELL_ASSERTION_RE,
    }.get(Path(path).suffix)
    return sum(
        1 for line in lines if ASSERTION_RE.search(line) or (extra_pattern and extra_pattern.search(line))
    )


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
    parser.add_argument("--branch", default=os.environ.get("PR_HEAD_REF"),
                        help="Exact PR source branch short name (default: PR_HEAD_REF)")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    if args.branch is None:
        parser.error("supply --branch or PR_HEAD_REF")
    repo = Path(args.repo).resolve()
    try:
        merge_base = run_git(repo, ["merge-base", args.base, args.head]).strip()
        rev_range = f"{merge_base}..{args.head}"
        changes = changed_paths(repo, rev_range)
        commits = pr_titles(repo, args.base, args.head)
    except RuntimeError as exc:
        print(f"META-GATE ERROR: {exc}", file=sys.stderr)
        return 2

    changed_files = sorted({path for _, old_path, new_path in changes for path in (old_path, new_path)})
    commit_subjects = [subject for _, subject in commits]

    governance_commits_valid = bool(commit_subjects) and all(
        GOVERNANCE_SUBJECT_RE.match(subj) for subj in commit_subjects
    )
    governance_authorized = args.allow_governance or governance_commits_valid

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

    # 1. Protected path tampering check
    protected_touched = [p for p in changed_files if is_protected_path(p)]
    if protected_touched and not governance_authorized:
        violations.append({
            "rule": "protected_path_modified",
            "files": ", ".join(protected_touched),
            "detail": (
                "Protected gate/governance paths modified without --allow-governance "
                f"or governance commit prefix (chore(harness): / ci: / build(gate):). "
                "Check each non-merge commit."
            ),
        })

    skill_paths = [path for path in changed_files if path.startswith("skills/") and not is_protected_path(path)]
    if protected_touched and skill_paths:
        violations.append({
            "rule": "mixed_governance_and_skills",
            "files": ", ".join(protected_touched + skill_paths),
            "detail": "Submit protected governance and skill changes separately.",
        })

    for status, old_path, new_path in changes:
        old_runner = discovered_test_runner(old_path)
        new_runner = discovered_test_runner(new_path)
        scan_added = Path(new_path).suffix.lower() in CODE_SUFFIXES and not (
            new_path == "scripts/meta_gate.py" and governance_authorized
        )
        scan_removed = is_test_file(old_path) and not args.allow_governance
        if not scan_added and not scan_removed:
            continue
        try:
            patch = run_git(repo, [
                "--literal-pathspecs", "diff", "--find-renames", "--unified=0",
                "--text", "--no-color", "--no-ext-diff", "--no-textconv", rev_range,
                "--", *dict.fromkeys((old_path, new_path)),
            ])
            added_lines, removed_lines = patch_lines(patch)
            if scan_added and Path(old_path).suffix.lower() not in CODE_SUFFIXES:
                added_lines = run_git(repo, ["show", f"{args.head}:{new_path}"]).split("\n")
            moved_out_of_test_discovery = old_runner is not None and old_runner != new_runner
            if scan_removed and (not is_test_file(new_path) or moved_out_of_test_discovery):
                removed_lines = run_git(repo, ["show", f"{merge_base}:{old_path}"]).split("\n")
                added_test_lines = []
            else:
                added_test_lines = added_lines
        except RuntimeError as exc:
            print(f"META-GATE ERROR: {exc}", file=sys.stderr)
            return 2

        if scan_added:
            for line in added_lines:
                if new_runner == "node" and JS_SKIP_OPTION_RE.search(line):
                    violations.append({
                        "rule": "new_test_skip:js_skip_option",
                        "files": new_path,
                        "detail": "Prohibited directive added.",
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
            removed_asserts = count_assertions(removed_lines, old_path)
            added_asserts = count_assertions(added_test_lines, new_path)
            if added_asserts < removed_asserts:
                violations.append({
                    "rule": "net_assertion_decrease",
                    "files": old_path,
                    "detail": f"assertions decreased from -{removed_asserts} to +{added_asserts}",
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
            "governance_authorized": governance_authorized,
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
