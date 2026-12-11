#!/usr/bin/env python3
"""Admission quality gate for personal-skills repository.

Validates:
  L1. Structure, taxonomy allowlist, unique naming, frontmatter contract,
      internal relative links, line budgets, forbidden artifacts, README sync.
  L2. Decoupling & OpSec: personal home paths, credentials/tokens, corporate
      intranet markers, optional local denylist (.gate-denylist.local.txt),
      and hardcoded model-version warnings.
  L3. Executable quality: Python AST syntax check, bash -n, node --check,
      and optional unit test execution (--run-tests).
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ALLOWED_CATEGORIES = (
    "engineering",
    "frontend-qa",
    "git-workflow",
    "writing",
    "meta",
)

SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_SKILL_NAME_LEN = 48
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

# Generic portability & secret rules (safe for public repositories).
HARD_SECRET_AND_PATH_PATTERNS = [
    ("personal_macos_home", re.compile(r"/Users/(?!<|\$|your[-_]?user|username|user\b|example\b)[A-Za-z0-9._-]+/")),
    ("personal_linux_home", re.compile(r"/home/(?!<|\$|your[-_]?user|username|user\b|example\b)[A-Za-z0-9._-]+/")),
    ("personal_win_home", re.compile(r"[A-Za-z]:\\Users\\(?!<|your[-_]?user|username|user\b)[A-Za-z0-9._-]+\\")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("openai_like_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{20,}\b")),
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("intranet_corp_domain", re.compile(r"\b[A-Za-z0-9-]+\.(?:corp|internal|intranet)\.[A-Za-z]{2,}\b", re.I)),
    ("chat_entity_id", re.compile(r"\b(?:cli|oc|ou|om)_[a-f0-9]{12,}\b")),
]

WARN_MODEL_HARDCODE_RE = re.compile(
    r"\b(?:gpt-[45](?:\.\d+)?|claude-(?:3|4)[.-][a-z0-9.-]+|gemini-[234][.-][a-z0-9.-]+)\b",
    re.I,
)
WARN_HARDCODED_SKILL_PATH_RE = re.compile(r"~/\.(?:agents|codex|claude|trae)/skills/[a-z0-9-]+/")
NON_TRIGGER_RE = re.compile(r"(不适用|不要使用|Do Not Use|When not to use|不适合|边界|Boundary)", re.I)
VERIFY_RE = re.compile(r"(验收|验证|自检|检查清单|校验|Verify|Verification|Checklist|断言)", re.I)

MD_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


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


def parse_frontmatter(text: str) -> tuple[str | None, str | None, str | None]:
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    if not m:
        return None, None, "missing YAML frontmatter block (`--- ... ---`)"
    fm = m.group(1)
    nm = re.search(r"^name:\s*(.+)$", fm, re.M)
    name = nm.group(1).strip().strip("\"'") if nm else None

    desc = None
    dm_block = re.search(r"^description:\s*[|>][-+]?\s*\n((?:[ \t]+.+\n?)+)", fm, re.M)
    if dm_block:
        desc = " ".join(l.strip() for l in dm_block.group(1).splitlines()).strip()
    else:
        dm_line = re.search(r"^description:\s*(.+)$", fm, re.M)
        if dm_line:
            desc = dm_line.group(1).strip().strip("\"'")
    return name, desc, None


def extract_relative_links(md_text: str) -> list[str]:
    # Strip fenced code blocks to avoid false positives on code examples.
    stripped = re.sub(r"```.*?```", "", md_text, flags=re.S)
    links: list[str] = []
    for m in MD_LINK_RE.finditer(stripped):
        target = m.group(1).strip()
        if not target or target.startswith(("http://", "https://", "mailto:", "#", "file://")):
            continue
        # Remove optional title or anchor
        target = target.split()[0].split("#")[0]
        if target:
            links.append(target)
    return links


def main() -> int:
    parser = argparse.ArgumentParser(description="Run admission quality gate on personal-skills.")
    parser.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent), help="Repository root")
    parser.add_argument("--strict", action="store_true", help="Treat warnings as failures")
    parser.add_argument("--run-tests", action="store_true", help="Execute bundled test_*.py scripts")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    skills_root = repo / "skills"
    readme_path = repo / "README.md"

    errors: list[str] = []
    warnings: list[str] = []
    discovered: list[dict[str, str]] = []
    seen_names: dict[str, str] = {}

    if not skills_root.is_dir():
        errors.append("L1: missing skills/ directory")
        return finish(errors, warnings, discovered, args)

    local_deny = load_local_denylist(repo)
    all_secret_patterns = HARD_SECRET_AND_PATH_PATTERNS + local_deny

    # L1: Check top-level entries under skills/
    for entry in sorted(skills_root.iterdir()):
        if entry.name in FORBIDDEN_NAMES:
            errors.append(f"L1: forbidden artifact at {entry.relative_to(repo)}")
            continue
        if not entry.is_dir():
            errors.append(f"L1: unexpected file directly under skills/: {entry.relative_to(repo)}")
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
                errors.append(f"L1: forbidden artifact at {skill_dir.relative_to(repo)}")
                continue
            if not skill_dir.is_dir():
                errors.append(f"L1: unexpected file directly under skills/{cat}/: {skill_dir.name}")
                continue

            sname = skill_dir.name
            rel_skill = f"skills/{cat}/{sname}"

            # Naming & global uniqueness
            if not SKILL_NAME_RE.match(sname) or len(sname) > MAX_SKILL_NAME_LEN:
                errors.append(f"L1 [{rel_skill}]: invalid skill name '{sname}' (must be kebab-case, <= {MAX_SKILL_NAME_LEN} chars)")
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

            # Frontmatter checks
            fm_name, fm_desc, fm_err = parse_frontmatter(md_text)
            if fm_err:
                errors.append(f"L1 [{rel_skill}]: {fm_err}")
            else:
                if fm_name != sname:
                    errors.append(f"L1 [{rel_skill}]: frontmatter name '{fm_name}' != directory '{sname}'")
                if not fm_desc:
                    errors.append(f"L1 [{rel_skill}]: missing frontmatter description")
                elif len(fm_desc) < MIN_DESC_LEN:
                    errors.append(f"L1 [{rel_skill}]: description too short ({len(fm_desc)} < {MIN_DESC_LEN} chars)")
                elif len(fm_desc) > MAX_DESC_LEN:
                    warnings.append(f"L1 [{rel_skill}]: description is long ({len(fm_desc)} > {MAX_DESC_LEN} chars)")

            # Line budget (progressive disclosure)
            if line_count > HARD_MAX_SKILL_LINES:
                errors.append(f"L1 [{rel_skill}]: SKILL.md exceeds hard limit ({line_count} > {HARD_MAX_SKILL_LINES} lines)")
            elif line_count > WARN_SKILL_LINES:
                warnings.append(
                    f"L1 [{rel_skill}]: SKILL.md is {line_count} lines (> {WARN_SKILL_LINES}); "
                    "consider moving detail to references/"
                )

            # Relative link check inside SKILL.md
            for rel_link in extract_relative_links(md_text):
                resolved = (skill_dir / rel_link).resolve()
                if not resolved.exists():
                    errors.append(f"L1 [{rel_skill}]: broken relative link '{rel_link}' in SKILL.md")

            # L4 hygiene warnings: explicit non-trigger boundary, verification section, portable script paths
            if not NON_TRIGGER_RE.search(md_text):
                warnings.append(f"L4 [{rel_skill}]: SKILL.md lacks explicit non-trigger/boundary guidance")
            if not VERIFY_RE.search(md_text):
                warnings.append(f"L4 [{rel_skill}]: SKILL.md lacks explicit verification/checklist section")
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

            # Walk all files in skill directory for L1 artifacts, L2 decoupling/secrets, L3 syntax
            for f in sorted(skill_dir.rglob("*")):
                if f.name in FORBIDDEN_NAMES or f.suffix in FORBIDDEN_SUFFIXES:
                    errors.append(f"L1 [{rel_skill}]: forbidden cache/junk artifact '{f.relative_to(repo)}'")
                    continue
                if not f.is_file():
                    continue
                if f.stat().st_size > MAX_FILE_BYTES:
                    errors.append(f"L1 [{rel_skill}]: file exceeds 2 MiB limit '{f.relative_to(repo)}'")

                if f.suffix.lower() not in BINARY_SUFFIXES:
                    txt = f.read_text(encoding="utf-8", errors="replace")
                    for lineno, line in enumerate(txt.splitlines(), 1):
                        for label, pat in all_secret_patterns:
                            if pat.search(line):
                                errors.append(
                                    f"L2 [{f.relative_to(repo)}:{lineno}]: matched '{label}' -> {line.strip()[:100]}"
                                )
                        if WARN_MODEL_HARDCODE_RE.search(line):
                            warnings.append(
                                f"L2 [{f.relative_to(repo)}:{lineno}]: hardcoded model version -> {line.strip()[:100]}"
                            )

                # L3 syntax checks
                if f.suffix == ".py":
                    try:
                        ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
                    except SyntaxError as exc:
                        errors.append(f"L3 [{f.relative_to(repo)}]: Python syntax error: {exc}")
                elif f.suffix == ".sh":
                    res = subprocess.run(["bash", "-n", str(f)], capture_output=True, text=True)
                    if res.returncode != 0:
                        errors.append(f"L3 [{f.relative_to(repo)}]: shell syntax error: {res.stderr.strip()}")
                elif f.suffix in (".js", ".mjs") and shutil.which("node"):
                    res = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
                    if res.returncode != 0:
                        errors.append(f"L3 [{f.relative_to(repo)}]: JS syntax error: {res.stderr.strip()}")

    # Check scripts/install.sh and scripts/gate.py syntax too
    for script_file in sorted((repo / "scripts").glob("*")):
        if script_file.suffix == ".sh":
            res = subprocess.run(["bash", "-n", str(script_file)], capture_output=True, text=True)
            if res.returncode != 0:
                errors.append(f"L3 [{script_file.relative_to(repo)}]: shell syntax error: {res.stderr.strip()}")
        elif script_file.suffix == ".py":
            try:
                ast.parse(script_file.read_text(encoding="utf-8"), filename=str(script_file))
            except SyntaxError as exc:
                errors.append(f"L3 [{script_file.relative_to(repo)}]: Python syntax error: {exc}")

    # L1: Verify README.md indexes every skill path
    if readme_path.is_file():
        readme_txt = readme_path.read_text(encoding="utf-8", errors="replace")
        for item in discovered:
            expected_link = f"{item['path']}/SKILL.md"
            if expected_link not in readme_txt:
                errors.append(f"L1 [README.md]: missing catalog entry for '{expected_link}'")
    else:
        errors.append("L1: missing README.md")

    # L3 optional: run self-contained test scripts inside skills/*/scripts/test_*.py
    if args.run_tests:
        for test_script in sorted(skills_root.rglob("scripts/test_*.py")):
            res = subprocess.run(
                [sys.executable, "-B", str(test_script)],
                cwd=str(test_script.parent.parent),
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
            if res.returncode != 0:
                errors.append(
                    f"L3 [test failed: {test_script.relative_to(repo)}]: "
                    f"{(res.stderr or res.stdout).strip()[:200]}"
                )

    return finish(errors, warnings, discovered, args)


def finish(errors: list[str], warnings: list[str], discovered: list[dict[str, str]], args: argparse.Namespace) -> int:
    passed = (len(errors) == 0) and (not args.strict or len(warnings) == 0)
    if args.json:
        print(json.dumps({
            "passed": passed,
            "skills_checked": len(discovered),
            "errors": errors,
            "warnings": warnings,
            "skills": discovered,
        }, ensure_ascii=False, indent=2))
    else:
        print(f"Skills checked: {len(discovered)} across {len(ALLOWED_CATEGORIES)} allowed categories")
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
