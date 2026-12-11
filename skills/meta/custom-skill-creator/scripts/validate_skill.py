#!/usr/bin/env python3
"""Validate a custom skill against a portable skill contract."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


FORBIDDEN_DOC_NAMES = {
    "README.md",
    "CHANGELOG.md",
    "INSTALLATION_GUIDE.md",
    "QUICK_REFERENCE.md",
}

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill_dir", type=Path)
    parser.add_argument(
        "--forbid-term",
        action="append",
        default=[],
        help="Context-specific term that must not appear in text files. Repeat as needed.",
    )
    return parser.parse_args()


def has_frontmatter(skill_md: Path) -> bool:
    if not skill_md.is_file():
        return False
    text = skill_md.read_text(encoding="utf-8")
    return text.startswith("---\n") and "\nname: " in text and "\ndescription: " in text


def main() -> int:
    args = parse_args()
    skill_dir = args.skill_dir
    skill_md = skill_dir / "SKILL.md"
    files = [path for path in skill_dir.rglob("*") if path.is_file()]
    forbidden = [path.as_posix() for path in files if path.name in FORBIDDEN_DOC_NAMES]
    text_files = []
    for path in files:
        try:
            text_files.append((path, path.read_text(encoding="utf-8")))
        except UnicodeDecodeError:
            continue
    coupling_hits = [
        {"file": path.as_posix(), "term": term}
        for path, text in text_files
        for term in args.forbid_term
        if term in text
    ]
    report = {
        "skill_dir": skill_dir.as_posix(),
        "frontmatter": has_frontmatter(skill_md),
        "has_references": (skill_dir / "references").is_dir(),
        "has_assets_templates": (skill_dir / "assets" / "templates").is_dir(),
        "has_scripts": (skill_dir / "scripts").is_dir(),
        "forbidden_docs": forbidden,
        "generic_coupling_hits": coupling_hits,
        "skill_md_lines": len(skill_md.read_text(encoding="utf-8").splitlines()) if skill_md.is_file() else 0,
    }
    report["status"] = (
        "pass" if report["frontmatter"] and not forbidden and not coupling_hits else "fail"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
