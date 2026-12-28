#!/usr/bin/env python3
"""Admission quality gate for personal-skills repository.

Validates:
  L1. Structure, taxonomy allowlist, unique naming, frontmatter contract,
      internal relative links, line budgets, forbidden artifacts, README sync.
  L2. Decoupling & OpSec: personal home paths, credentials/tokens, corporate
      intranet/env-header/LAN markers, optional local denylist
      (.gate-denylist.local.txt), and hardcoded model-version warnings.
  L3. Executable quality: Python AST syntax check, bash -n (Windows Git Bash
      aware), node --check, Python CLI --help smoke checks, and full unit test
      execution (scripts/test_*.py, tests/test_*.py, tests/*.test.mjs) by default.
"""

from __future__ import annotations

import argparse
import ast
from collections import Counter
import json
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path

# The portable creator and this gate enforce the same Skill contract.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from meta_gate import (
    SHELL_TEST_ALLOWLIST_PATH,
    SHELL_TEST_POLICY_DOC,
    is_policy_shell_test_script,
    validate_shell_test_allowlist,
)
from skill_contracts import check_local, unique_keys
sys.path.pop(0)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/meta/custom-skill-creator/scripts"))
from validate_skill import guidance_issues, invalid_resource_links, is_draft, parse_frontmatter, validate_name
sys.path.pop(0)

ALLOWED_CATEGORIES = (
    "engineering",
    "frontend-qa",
    "git-workflow",
    "writing",
    "meta",
)

MIN_DESC_LEN = 20
MAX_DESC_LEN = 600
HARD_MAX_SKILL_LINES = 350
WARN_SKILL_LINES = 220
MAX_FILE_BYTES = 2 * 1024 * 1024  # 2 MiB

FORBIDDEN_NAMES = {".DS_Store", "Thumbs.db", "__pycache__", "node_modules", ".venv", ".pytest_cache"}
FORBIDDEN_SUFFIXES = {".pyc", ".pyo", ".swp", ".swo"}

BINARY_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".pdf", ".zip", ".tar", ".gz", ".woff", ".woff2",
}

# Generic portability & OpSec rules (safe for public repositories; no company names hardcoded).
HARD_SECRET_AND_PATH_PATTERNS = [
    ("personal_macos_home", re.compile(r"/Users/(?!<|\$|your[-_]?user|username|user\b|example\b)[A-Za-z0-9._-]+/")),
    ("personal_linux_home", re.compile(r"/home/(?!<|\$|your[-_]?user|username|user\b|example\b)[A-Za-z0-9._-]+/")),
    ("personal_win_home", re.compile(r"[A-Za-z]:\\Users\\(?!<|your[-_]?user|username|user\b)[A-Za-z0-9._-]+\\")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("openai_like_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{20,}\b")),
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("intranet_corp_domain", re.compile(r"\b[A-Za-z0-9-]+\.(?:corp|internal|intranet|private|lan)\.[A-Za-z]{2,}\b", re.I)),
    ("internal_env_header", re.compile(r"\bx-[a-z0-9]{2,4}-env(?:-[a-z0-9]+)?\b", re.I)),
    ("internal_boe_marker", re.compile(r"\bboe_[A-Za-z0-9_]+\b", re.I)),
    (
        "private_lan_endpoint",
        re.compile(
            r"https?://(?:192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
            r"|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})(?::\d+)?\b"
        ),
    ),
    ("chat_entity_id", re.compile(r"\b(?:cli|oc|ou|om)_[a-f0-9]{12,}\b")),
]

WARN_MODEL_HARDCODE_RE = re.compile(
    r"\b(?:gpt-[45](?:\.\d+)?|claude-(?:3|4)[.-][a-z0-9.-]+|gemini-[234][.-][a-z0-9.-]+)\b",
    re.I,
)
# Protected by the governance partition. The Skill lands in a separate PR.
# These are literal protocol identifiers, including negative test cases, not
# permission to use the models. Only list IDs matched by the warning above.
MODEL_CONTRACT_SKILL = "skills/engineering/agent-dispatch-coordinator"
MODEL_CONTRACT_FILES = frozenset({"references/dispatch.md", "assets/examples/cases.json"})
MODEL_CONTRACT_IDS = frozenset({"gemini-4-neon", "gemini-4-carbon", "gemini-4-hydrogen"})

WARN_HARDCODED_SKILL_PATH_RE = re.compile(r"~/\.(?:agents|codex|claude|trae)/skills/[a-z0-9-]+/")

RAN_TESTS_RE = re.compile(r"^Ran (\d+) tests? in ", re.M)
SKIPPED_TESTS_RE = re.compile(r"^(?:OK|FAILED) \(.*\bskipped=(\d+)", re.M)

# Key Python CLI entrypoints under skills/ for import/CLI smoke checks.
# Tuple of (relative_path, posix_only).
KEY_PYTHON_CLIS: tuple[tuple[str, bool], ...] = (
    ("skills/frontend-qa/ui-screenshot-comparator/scripts/compare_ui.py", False),
    ("skills/frontend-qa/ui-screenshot-comparator/scripts/calibrate.py", False),
    ("skills/frontend-qa/ui-screenshot-comparator/scripts/check_prerequisites.py", False),
    ("skills/meta/custom-skill-creator/scripts/validate_skill.py", False),
    ("skills/meta/custom-skill-creator/scripts/scaffold_skill.py", False),
    ("skills/engineering/worktree-coordinator/scripts/agent-collaboration.py", False),
    ("skills/meta/skill-evaluator/scripts/evidence.py", False),
    ("skills/git-workflow/worktree-change-classifier/scripts/bucket.py", False),
    ("skills/engineering/engineering-controls-auditor/scripts/check_delivery.py", False),
    ("skills/engineering/open-source-maintainer/scripts/assess.py", False),
    ("skills/engineering/quality-assurance-coordinator/scripts/check_pr_runs.py", False),
    ("skills/engineering/session-coordinator/scripts/check_handoff.py", False),
    ("skills/engineering/semantic-decision-optimizer/scripts/ablation.py", False),
    ("skills/engineering/semantic-decision-optimizer/scripts/compare_routes.py", False),
    ("skills/engineering/semantic-decision-optimizer/scripts/coverage_eval.py", False),
    ("skills/engineering/semantic-decision-optimizer/scripts/maintenance_shadow.py", False),
    ("skills/engineering/semantic-decision-optimizer/scripts/reliability.py", False),
    ("skills/engineering/semantic-decision-optimizer/scripts/replay.py", False),
    ("skills/engineering/semantic-decision-optimizer/scripts/route.py", False),
    ("skills/engineering/semantic-decision-optimizer/scripts/shortlist.py", False),
    ("skills/engineering/semantic-decision-optimizer/scripts/strategy.py", False),
    ("skills/engineering/semantic-decision-optimizer/scripts/variants.py", False),
    ("skills/engineering/semantic-decision-optimizer/scripts/views.py", False),
)


def python_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def to_msys_path(path: Path) -> str:
    resolved = path.resolve()
    drive = resolved.drive.rstrip(":").lower()
    posix = resolved.as_posix()
    if drive and len(posix) >= 2 and posix[1] == ":":
        return f"/{drive}{posix[2:]}"
    return posix


def to_wsl_path(path: Path) -> str:
    resolved = path.resolve()
    drive = resolved.drive.rstrip(":").lower()
    posix = resolved.as_posix()
    if drive and len(posix) >= 2 and posix[1] == ":":
        return f"/mnt/{drive}{posix[2:]}"
    return posix


def resolve_bash_runner() -> tuple[str | None, str]:
    """Return (bash_executable, path_style) where path_style is 'native', 'msys', or 'wsl'."""
    if os.name != "nt":
        return shutil.which("bash"), "native"

    candidates: list[Path] = []
    git_exe = shutil.which("git")
    if git_exe:
        git_root = Path(git_exe).resolve().parent.parent
        candidates.extend([
            git_root / "bin" / "bash.exe",
            git_root / "usr" / "bin" / "bash.exe",
        ])
    candidates.extend([
        Path(r"C:\Program Files\Git\bin\bash.exe"),
        Path(r"C:\Program Files\Git\usr\bin\bash.exe"),
        Path(r"C:\Program Files (x86)\Git\bin\bash.exe"),
        Path(r"C:\Program Files (x86)\Git\usr\bin\bash.exe"),
    ])
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate), "msys"

    fallback = shutil.which("bash")
    if fallback:
        lower = fallback.lower()
        if "system32" in lower or "windowsapps" in lower:
            return fallback, "wsl"
        return fallback, "msys"
    return None, "native"


def check_python(path: Path, relative: str, errors: list[str]) -> None:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as exc:
        errors.append(f"L3 [{relative}]: Python syntax error: {exc}")
        return

    # unittest dictates the spelling of its lifecycle methods.
    hooks = {"setUp", "tearDown", "setUpClass", "tearDownClass", "asyncSetUp", "asyncTearDown"}
    for parent in ast.walk(tree):
        for node in ast.iter_child_nodes(parent):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if isinstance(parent, ast.ClassDef) and node.name in hooks:
                continue
            if not re.fullmatch(r"_*[a-z][a-z0-9]*(?:_[a-z0-9]+)*_*", node.name):
                errors.append(f"L3 [{relative}:{node.lineno}]: expected snake_case function name")


def check_shell_syntax(script_path: Path, bash_exe: str | None, path_style: str) -> str | None:
    if not bash_exe:
        return "bash executable not found"
    if path_style == "msys":
        target = to_msys_path(script_path)
    elif path_style == "wsl":
        target = to_wsl_path(script_path)
    else:
        target = str(script_path)
    res = subprocess.run([bash_exe, "-n", target], capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), text=True)
    if res.returncode != 0:
        return (res.stderr or res.stdout).strip()
    return None


def load_local_denylist(repo_root: Path) -> list[tuple[str, re.Pattern[str]]]:
    deny_file = repo_root / ".gate-denylist.local.txt"
    patterns: list[tuple[str, re.Pattern[str]]] = []
    if not deny_file.exists():
        return patterns
    for idx, raw in enumerate(deny_file.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        patterns.append((f"local_denylist_L{idx}", re.compile(line, re.I)))
    return patterns


def visible_lines(text: str):
    """Yield visible source lines in the README format, preserving line numbers."""
    closing = None
    comment = False
    for number, line in enumerate(text.splitlines(), 1):
        if closing:
            if closing.search(line):
                closing = None
            continue
        if not comment:
            opening = re.match(r" {0,3}(`{3,}|~{3,})", line)
            if opening:
                marker = opening[1]
                closing = re.compile(r"^ {0,3}" + marker[0] + "{" + str(len(marker)) + r",}[ \t]*$")
                continue
            block = re.match(r" {0,3}<(pre|script|style|textarea)\b", line, re.I)
            if block:
                end = re.compile(r"</" + block[1] + ">", re.I)
                if not end.search(line):
                    closing = end
                continue
        visible = ""
        while comment or "<!--" in line:
            if not comment:
                prefix, _, line = line.partition("<!--")
                visible += prefix
            _, end, line = line.partition("-->")
            comment = not end
            if comment:
                break
        line = (visible + line).rstrip()
        if line:
            yield number, line


def reject_json_constant(value: str) -> None:
    raise ValueError("non-finite number in model contract")


def model_contract_lines(path: Path, text: str) -> set[int] | range:
    """Return eligible lines only for a declared, registered contract resource."""
    if path.resolve() != path or "\ufffd" in text:
        return set()
    raw_lines = text.splitlines()
    if path.suffix == ".md":
        heading = "## 模型白名单与契约映射"
        lines = set()
        active = False
        for number, line in visible_lines(text):
            visible = raw_lines[number - 1].rstrip() == line
            if re.match(r" {0,3}#{1,2}(?:\s|$)", line):
                active = visible and line == heading
            elif active and visible:
                lines.add(number)
        return lines

    try:
        data = json.loads(text, object_pairs_hook=unique_keys, parse_constant=reject_json_constant)
    except (ValueError, RecursionError):
        return set()
    if not isinstance(data, dict) or data.get("purpose") != "offline-model-contract":
        return set()
    flags = data.get("invariants")
    if (not isinstance(flags, dict) or flags.get("execution_allowed") is not False
            or flags.get("dispatch") is not False):
        return set()
    return range(1, len(raw_lines) + 1)


def catalog_rows(lines, title, header, filename, errors):
    """Only the category tables under the localized catalog heading count."""
    active = False
    sections = 0
    groups = set()
    table_end = None
    for n, line in lines.items():
        if line.startswith("## "):
            active = line == title
            sections += int(active)
            table_end = None
        elif active and line.startswith("### "):
            heading = re.match(r"### [0-9]+\. `([a-z-]+)/`", line)
            if not heading or heading[1] in groups:
                errors.append(f"L1 [{filename}:{n}]: invalid or duplicate category")
                continue
            group = heading[1]
            groups.add(group)
            if (lines.get(n + 1) != header or lines.get(n + 2) != "| --- | --- | --- |"
                    or not lines.get(n + 3, "").startswith("|")):
                errors.append(f"L1 [{filename}:{n}]: invalid catalog header")
            table_end = n + 2
        elif active and table_end is not None and n > table_end:
            if n != table_end + 1 and "|" not in line:
                continue
            row = re.fullmatch(r"\|\s*\[`([^`\]]+)`\]\(([^)]+)\)\s*\|([^|]+)\|([^|]+)\|", line)
            if (n != table_end + 1 or not row or not row[3].strip() or not row[4].strip()
                    or row[2] != f"skills/{group}/{row[1]}/SKILL.md"):
                errors.append(f"L1 [{filename}:{n}]: malformed or misplaced catalog entry")
            else:
                yield row[1], row[2]
            table_end = n
    if sections != 1:
        errors.append(f"L1 [{filename}]: expected one {title} section")


def check_indexes(repo: Path, discovered: list[dict[str, str]], errors: list[str]) -> None:
    expected = Counter((item["name"], item["path"] + "/SKILL.md") for item in discovered)
    filenames = {p.name for p in repo.iterdir() if p.is_file()}
    for filename, title, header, current, switch in (
        ("README.md", "## Skill catalog", "| Skill | Purpose | Resources |", "English", "[简体中文](README.zh-CN.md)"),
        ("README.zh-CN.md", "## 技能清单", "| Skill | 用途 | 配套资源 |", "简体中文", "[English](README.md)"),
    ):
        if filename not in filenames:
            errors.append(f"L1: missing {filename}")
            continue
        lines = dict(visible_lines((repo / filename).read_text(encoding="utf-8", errors="replace")))
        top = [line for number, line in lines.items() if number <= 8]
        label = rf"(?:{current}|\*\*{current}\*\*)"
        separator = r"\s*[·|/]\s*"
        link = re.escape(switch)
        nav = rf"(?:{label}{separator}{link}|{link}{separator}{label}|{link})"
        if len(top) < 2 or not top[0].startswith("# ") or not re.fullmatch(nav, top[1]):
            errors.append(f"L1 [{filename}]: expected visible language switch below title: {switch}")
        actual = Counter(catalog_rows(lines, title, header, filename, errors))
        for entry in expected - actual:
            errors.append(f"L1 [{filename}]: missing catalog entry for {entry}")
        for entry in actual - expected:
            errors.append(f"L1 [{filename}]: unexpected or duplicate catalog entry for {entry}")


def check_shell_test_allowlist(repo: Path, errors: list[str]) -> None:
    """Validate repository-wide consistency of the shell test allowlist."""
    allowlist_file = repo / SHELL_TEST_ALLOWLIST_PATH
    if not allowlist_file.is_file():
        errors.append(
            f"L1 [{SHELL_TEST_ALLOWLIST_PATH}]: missing shell test allowlist (policy: {SHELL_TEST_POLICY_DOC})"
        )
        return
    try:
        raw_text = allowlist_file.read_text(encoding="utf-8")
    except OSError as exc:
        errors.append(f"L1 [{SHELL_TEST_ALLOWLIST_PATH}]: unable to read allowlist: {exc}")
        return
    entries, schema_errors = validate_shell_test_allowlist(raw_text)
    if schema_errors:
        for issue in schema_errors:
            errors.append(
                f"L1 [{SHELL_TEST_ALLOWLIST_PATH}]: {issue} (policy: {SHELL_TEST_POLICY_DOC})"
            )
        return

    skip_dirs = FORBIDDEN_NAMES | {".git"}
    discovered_shell_tests: set[str] = set()
    for root, dirs, files in os.walk(repo):
        dirs[:] = sorted(d for d in dirs if d not in skip_dirs)
        root_path = Path(root)
        for filename in sorted(files):
            rel_posix = (root_path / filename).relative_to(repo).as_posix()
            if is_policy_shell_test_script(rel_posix):
                discovered_shell_tests.add(rel_posix)

    for rel_posix in sorted(discovered_shell_tests):
        if rel_posix not in entries:
            errors.append(
                f"L1 [{rel_posix}]: unlisted shell test script; migrate to Python tests "
                f"or request maintainer allowlist approval (policy: {SHELL_TEST_POLICY_DOC})"
            )
    for rel_posix, entry in sorted(entries.items()):
        if entry["state"] == "approved" and not (repo / rel_posix).is_file():
            errors.append(
                f"L1 [{SHELL_TEST_ALLOWLIST_PATH}]: approved entry file does not exist: {rel_posix}"
            )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run admission quality gate on personal-skills.")
    parser.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent), help="Repository root")
    parser.add_argument("--strict", action="store_true", help="Treat warnings as failures")
    parser.add_argument(
        "--run-tests",
        action="store_true",
        help="Execute bundled unit tests (enabled by default; retained for compatibility)",
    )
    parser.add_argument("--skip-tests", action="store_true", help="Explicitly skip bundled unit tests")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    parser.add_argument("--jobs", type=int, choices=(1, 2), default=1,
                        help="Concurrent Python unittest discovery processes (default: 1)")
    parser.add_argument("--timings", action="store_true", help="Print per-suite wall times to stderr")
    args = parser.parse_args()

    should_run_tests = not args.skip_tests or args.run_tests

    repo = Path(args.repo).resolve()
    skills_root = repo / "skills"
    bash_exe, bash_path_style = resolve_bash_runner()
    node_exe = shutil.which("node")
    py_env = python_env()

    errors: list[str] = []
    warnings: list[str] = []
    discovered: list[dict[str, str]] = []
    seen_names: dict[str, str] = {}
    cli_smokes: list[str] = []
    test_suites: list[dict[str, object]] = []
    skipped = [] if should_run_tests else ["Skill unit tests (--skip-tests)"]

    if not skills_root.is_dir():
        errors.append("L1: missing skills/ directory")
        return finish(errors, warnings, discovered, cli_smokes, test_suites, skipped, args)

    local_deny = load_local_denylist(repo)
    all_secret_patterns = HARD_SECRET_AND_PATH_PATTERNS + local_deny
    contract_paths = set()
    for resource in MODEL_CONTRACT_FILES:
        if isinstance(resource, str) and re.fullmatch(
            r"references/[a-z0-9-]+\.md|assets/examples/[a-z0-9-]+\.json", resource
        ):
            contract_paths.add(f"{MODEL_CONTRACT_SKILL}/{resource}")
        else:
            errors.append(f"L2 [{MODEL_CONTRACT_SKILL}/{resource}]: invalid model contract path")

    def diagnostic(text: str) -> str:
        return "\n".join(
            "[redacted]" if any(pattern.search(line) for _, pattern in all_secret_patterns) else line
            for line in text.splitlines()
        )

    def check_javascript_syntax(script_file: Path, rel_posix: str) -> None:
        if not node_exe:
            errors.append(f"L3 [{rel_posix}]: node executable not found")
            return
        res = subprocess.run(
            [node_exe, "--check", str(script_file)],
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            text=True,
        )
        if res.returncode != 0:
            errors.append(f"L3 [{rel_posix}]: JS syntax error: {diagnostic(res.stderr.strip())}")

    # L1: Check top-level entries under skills/
    for entry in sorted(skills_root.iterdir()):
        if entry.name in FORBIDDEN_NAMES:
            errors.append(f"L1: forbidden artifact at {entry.relative_to(repo).as_posix()}")
            continue
        if not entry.is_dir():
            errors.append(f"L1: unexpected file directly under skills/: {entry.relative_to(repo).as_posix()}")
            continue
        if entry.name not in ALLOWED_CATEGORIES:
            errors.append(
                f"L1: unknown category '{entry.name}' under skills/ "
                f"(allowed: {', '.join(ALLOWED_CATEGORIES)})"
            )
            continue

        cat = entry.name
        for skill_dir in sorted(entry.iterdir()):
            if skill_dir.name in FORBIDDEN_NAMES:
                errors.append(f"L1: forbidden artifact at {skill_dir.relative_to(repo).as_posix()}")
                continue
            if not skill_dir.is_dir():
                errors.append(f"L1: unexpected file directly under skills/{cat}/: {skill_dir.name}")
                continue

            sname = skill_dir.name
            rel_skill = f"skills/{cat}/{sname}"

            if not validate_name(sname):
                errors.append(
                    f"L1 [{rel_skill}]: invalid skill name '{sname}' "
                    f"(must be kebab-case, <= 48 chars)"
                )
            if sname in seen_names:
                errors.append(f"L1 [{rel_skill}]: duplicate skill name '{sname}' (also in {seen_names[sname]})")
            else:
                seen_names[sname] = rel_skill

            skill_md = skill_dir / "SKILL.md"
            if not skill_md.is_file():
                errors.append(f"L1 [{rel_skill}]: missing required SKILL.md")
                continue

            md_text = skill_md.read_text(encoding="utf-8", errors="replace")
            line_count = len(md_text.splitlines())

            fm_name, fm_desc, fm_err = parse_frontmatter(md_text)
            if fm_err:
                errors.append(f"L1 [{rel_skill}]: {fm_err}")
            else:
                if fm_name != sname:
                    errors.append(f"L1 [{rel_skill}]: frontmatter name must match directory name")
                if not fm_desc:
                    errors.append(f"L1 [{rel_skill}]: missing frontmatter description")
                elif len(fm_desc) < MIN_DESC_LEN:
                    errors.append(f"L1 [{rel_skill}]: description too short ({len(fm_desc)} < {MIN_DESC_LEN} chars)")
                elif len(fm_desc) > MAX_DESC_LEN:
                    errors.append(f"L1 [{rel_skill}]: description is too long ({len(fm_desc)} > {MAX_DESC_LEN} chars)")

            if line_count > HARD_MAX_SKILL_LINES:
                errors.append(
                    f"L1 [{rel_skill}]: SKILL.md exceeds hard limit ({line_count} > {HARD_MAX_SKILL_LINES} lines)"
                )
            elif line_count > WARN_SKILL_LINES:
                warnings.append(
                    f"L1 [{rel_skill}]: SKILL.md is {line_count} lines (> {WARN_SKILL_LINES}); "
                    "consider moving detail to references/"
                )

            if is_draft(md_text):
                errors.append(f"L1 [{rel_skill}]: unfilled scaffold placeholders in SKILL.md")
            for link in invalid_resource_links(skill_dir, md_text):
                errors.append(f"L1 [{rel_skill}]: unresolved or out-of-scope resource in SKILL.md: {diagnostic(link)}")

            for issue in guidance_issues(md_text):
                warnings.append(f"L4 [{rel_skill}]: {issue}")
            if WARN_HARDCODED_SKILL_PATH_RE.search(md_text):
                warnings.append(
                    f"L2 [{rel_skill}]: SKILL.md hardcodes ~/.<client>/skills/<name>/ path; prefer relative scripts/ paths"
                )

            discovered.append({
                "category": cat,
                "name": sname,
                "path": rel_skill,
                "lines": str(line_count),
            })

            # Require both exact paths once the owning Skill is present. Compare
            # the discovered spelling even on case-insensitive filesystems.
            pending = contract_paths.copy() if rel_skill == MODEL_CONTRACT_SKILL else set()
            for f in sorted(skill_dir.rglob("*")):
                rel_posix = f.relative_to(repo).as_posix()
                if f.name in FORBIDDEN_NAMES or f.suffix in FORBIDDEN_SUFFIXES:
                    errors.append(f"L1 [{rel_skill}]: forbidden cache/junk artifact '{rel_posix}'")
                    continue
                if not f.is_file():
                    continue
                if f.stat().st_size > MAX_FILE_BYTES:
                    errors.append(f"L1 [{rel_skill}]: file exceeds 2 MiB limit '{rel_posix}'")

                if f.suffix.lower() not in BINARY_SUFFIXES:
                    txt = md_text if f == skill_md else f.read_text(encoding="utf-8", errors="replace")
                    eligible: set[int] | range = set()
                    if rel_posix in pending:
                        pending.remove(rel_posix)
                        eligible = model_contract_lines(f, txt)
                        if not eligible:
                            errors.append(f"L2 [{rel_posix}]: invalid model contract resource or declaration")
                    for lineno, line in enumerate(txt.splitlines(), 1):
                        for label, pat in all_secret_patterns:
                            if pat.search(line):
                                errors.append(f"L2 [{rel_posix}:{lineno}]: matched '{label}'")
                        if any(lineno not in eligible or match[0] not in MODEL_CONTRACT_IDS
                               for match in WARN_MODEL_HARDCODE_RE.finditer(line)):
                            warnings.append(
                                f"L2 [{rel_posix}:{lineno}]: hardcoded model version"
                            )

                if f.suffix == ".py":
                    check_python(f, rel_posix, errors)
                elif f.suffix == ".sh":
                    sh_err = check_shell_syntax(f, bash_exe, bash_path_style)
                    if sh_err:
                        errors.append(f"L3 [{rel_posix}]: shell syntax error: {diagnostic(sh_err)}")
                elif f.suffix in (".js", ".mjs", ".cjs"):
                    check_javascript_syntax(f, rel_posix)

            for missing in sorted(pending):
                errors.append(f"L2 [{missing}]: missing model contract path")

    # Check repo-level scripts/ syntax
    for script_file in sorted((repo / "scripts").glob("*")):
        rel_posix = script_file.relative_to(repo).as_posix()
        if script_file.suffix == ".sh":
            sh_err = check_shell_syntax(script_file, bash_exe, bash_path_style)
            if sh_err:
                errors.append(f"L3 [{rel_posix}]: shell syntax error: {diagnostic(sh_err)}")
        elif script_file.suffix == ".py":
            check_python(script_file, rel_posix, errors)

    # L2/L3: Scan CI helper scripts separately from the Skill tree so secrets
    # or syntax regressions in .github/scripts cannot bypass admission checks.
    github_scripts = repo / ".github" / "scripts"
    if github_scripts.is_dir():
        for script_file in sorted(github_scripts.rglob("*")):
            if not script_file.is_file():
                continue
            rel_posix = script_file.relative_to(repo).as_posix()
            if script_file.suffix.lower() not in BINARY_SUFFIXES:
                txt = script_file.read_text(encoding="utf-8", errors="replace")
                for lineno, line in enumerate(txt.splitlines(), 1):
                    for label, pat in all_secret_patterns:
                        if pat.search(line):
                            errors.append(f"L2 [{rel_posix}:{lineno}]: matched '{label}'")
            if script_file.suffix == ".py":
                check_python(script_file, rel_posix, errors)
            elif script_file.suffix == ".sh":
                sh_err = check_shell_syntax(script_file, bash_exe, bash_path_style)
                if sh_err:
                    errors.append(f"L3 [{rel_posix}]: shell syntax error: {diagnostic(sh_err)}")
            elif script_file.suffix in (".js", ".mjs", ".cjs"):
                check_javascript_syntax(script_file, rel_posix)

    check_indexes(repo, discovered, errors)
    check_shell_test_allowlist(repo, errors)
    for issue in check_local(repo):
        errors.append(f"L1 [.harness/skills.json]: {issue}")

    # L3: Import & CLI --help smoke checks for key Python scripts under skills/
    smoke_jobs: list[tuple[str, Path]] = []
    smoke_slots: list[tuple[str, str, Path | None]] = []
    for rel_cli, posix_only in KEY_PYTHON_CLIS:
        cli_path = repo / rel_cli
        if not (repo / Path(*Path(rel_cli).parts[:3])).is_dir():
            continue
        if not cli_path.is_file():
            smoke_slots.append(("missing", rel_cli, cli_path))
            continue
        if posix_only and os.name == "nt":
            smoke_slots.append(("skip", rel_cli, cli_path))
            continue
        smoke_slots.append(("run", rel_cli, cli_path))
        smoke_jobs.append((rel_cli, cli_path))

    def run_cli_smoke(job: tuple[str, Path]) -> str | None:
        rel_cli, cli_path = job
        res = subprocess.run(
            [sys.executable, "-B", str(cli_path), "--help"],
            cwd=str(cli_path.parent.parent),
            capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            text=True,
            env=py_env,
        )
        if res.returncode != 0:
            return f"L3 [CLI smoke failed: {rel_cli}]: {diagnostic((res.stderr or res.stdout).strip())[:200]}"
        return None

    if len(smoke_jobs) > 1:
        with ThreadPoolExecutor(max_workers=min(8, len(smoke_jobs))) as pool:
            smoke_results = list(pool.map(run_cli_smoke, smoke_jobs))
    else:
        smoke_results = [run_cli_smoke(job) for job in smoke_jobs]
    result_iter = iter(smoke_results)
    for kind, rel_cli, _ in smoke_slots:
        if kind == "missing":
            errors.append(f"L3 [{rel_cli}]: declared CLI is missing")
        elif kind == "skip":
            skipped.append(f"{rel_cli} (POSIX only)")
        else:
            smoke_error = next(result_iter)
            if smoke_error is not None:
                errors.append(smoke_error)
            else:
                cli_smokes.append(rel_cli)

    def record_test_result(rel_posix: str, res: subprocess.CompletedProcess[str], count: int, elapsed: float) -> None:
        if args.timings:
            print(f"Suite {elapsed:.3f}s {diagnostic(rel_posix)}", file=sys.stderr)
        test_suites.append({"suite": rel_posix, "passed": res.returncode == 0 and count > 0, "tests": count})
        if res.returncode != 0:
            errors.append(f"L3 [test suite failed: {rel_posix}]: {diagnostic((res.stderr or res.stdout).strip())[:2000]}")
        elif count == 0:
            errors.append(f"L3 [{rel_posix}]: test suite reported zero executed tests")

    def python_test_count(res: subprocess.CompletedProcess[str]) -> int:
        # unittest writes its summary to stderr. A test's stdout may contain arbitrary text.
        ran = RAN_TESTS_RE.search(res.stderr)
        skipped_tests = SKIPPED_TESTS_RE.search(res.stderr)
        return max(0, (int(ran[1]) if ran else 0) - (int(skipped_tests[1]) if skipped_tests else 0))

    def run_suite(command: list[str], cwd: Path, **options) -> tuple[subprocess.CompletedProcess[str], float]:
        start = time.perf_counter()
        result = subprocess.run(
            command, cwd=str(cwd), capture_output=True, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **options,
        )
        return result, time.perf_counter() - start

    def run_discovery(directory: Path) -> tuple[subprocess.CompletedProcess[str], float]:
        return run_suite(
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", str(directory), "-p", "test_*.py"],
            directory.parent, env=py_env,
        )

    # Keep each discovery in its own process. Collect results in the original
    # order so a later failure cannot hide an earlier one or race the report.
    if should_run_tests:
        for test_script in sorted(skills_root.rglob("scripts/test_*.py")):
            res, elapsed = run_suite([sys.executable, "-B", str(test_script)], test_script.parent.parent, env=py_env)
            record_test_result(test_script.relative_to(repo).as_posix(), res, python_test_count(res), elapsed)

        test_dirs = sorted({p.parent for p in skills_root.rglob("tests/test_*.py")})
        workers = ThreadPoolExecutor(max_workers=args.jobs) if args.jobs > 1 else nullcontext()
        with workers as pool:
            dispatch = pool.map if pool else map
            for directory, (res, elapsed) in zip(test_dirs, dispatch(run_discovery, test_dirs), strict=True):
                record_test_result(directory.relative_to(repo).as_posix(), res, python_test_count(res), elapsed)

        if node_exe:
            for test_script in sorted(skills_root.rglob("tests/*.test.mjs")):
                rel_posix = test_script.relative_to(repo).as_posix()
                res, elapsed = run_suite(
                    [node_exe, "--test", "--experimental-test-isolation=none", "--test-reporter=junit", str(test_script)],
                    test_script.parent.parent, encoding="utf-8", errors="replace",
                )
                try:
                    report = ET.fromstring(res.stdout)
                    # Node emits a file-level testcase even when there are no real tests.
                    count = sum(
                        case.find("skipped") is None and case.get("name") not in {case.get("file"), str(test_script), test_script.as_posix()}
                        for case in report.iter("testcase")
                    )
                except ET.ParseError:
                    count = 0
                record_test_result(rel_posix, res, count, elapsed)

    return finish(errors, warnings, discovered, cli_smokes, test_suites, skipped, args)


def finish(
    errors: list[str],
    warnings: list[str],
    discovered: list[dict[str, str]],
    cli_smokes: list[str],
    test_suites: list[dict[str, object]],
    skipped: list[str],
    args: argparse.Namespace,
) -> int:
    passed = (len(errors) == 0) and (not args.strict or len(warnings) == 0)
    total_tests = sum(int(s["tests"]) for s in test_suites)
    if args.json:
        print(json.dumps({
            "passed": passed,
            "skills_checked": len(discovered),
            "cli_smokes_passed": len(cli_smokes),
            "tests_executed": total_tests,
            "test_suites": test_suites,
            "skipped": skipped,
            "errors": errors,
            "warnings": warnings,
            "skills": discovered,
        }, ensure_ascii=False, indent=2))
    else:
        print(f"Skills checked: {len(discovered)} across {len(ALLOWED_CATEGORIES)} allowed categories")
        print(f"CLI smokes passed: {len(cli_smokes)}")
        for item in skipped:
            print(f"Skipped: {item}")
        if test_suites:
            suites_ok = sum(1 for s in test_suites if s["passed"])
            print(f"Unit tests: {total_tests} tests across {suites_ok}/{len(test_suites)} suites")
        if warnings:
            print(f"\nWarnings ({len(warnings)}):")
            for w in warnings:
                print(f"  [WARN] {w}")
        if errors:
            print(f"\nErrors ({len(errors)}):")
            for e in errors:
                print(f"  [FAIL] {e}")
        print(f"\nGATE RESULT: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
