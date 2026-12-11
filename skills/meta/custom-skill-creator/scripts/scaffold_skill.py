#!/usr/bin/env python3
"""Scaffold a portable custom skill directory."""

from __future__ import annotations

import argparse
from pathlib import Path


SKILL_TEMPLATE = """---
name: {name}
description: {description}
---

# {title}

## Use When

- <trigger condition>

## Do Not Use When

- <boundary condition>

## Standard Flow

1. Read only the reference needed for the current decision.
2. Complete inversion gate when scope, cost, mutation, or safety is unclear.
3. Execute scripts for repeatable details.
4. Validate before final response.

## References

- `references/pipeline-gates.md`
- `references/output-format.md`

## Final Report

Use `assets/templates/final-report.md`.
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill_dir", type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--description", required=True)
    parser.add_argument("--title")
    return parser.parse_args()


def write_new(path: Path, content: str) -> None:
    if path.exists():
        raise SystemExit(f"refusing to overwrite existing file: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def main() -> int:
    args = parse_args()
    title = args.title or args.name.replace("-", " ").title()
    args.skill_dir.mkdir(parents=True, exist_ok=False)
    (args.skill_dir / "references").mkdir()
    (args.skill_dir / "scripts").mkdir()
    (args.skill_dir / "assets" / "templates").mkdir(parents=True)
    write_new(args.skill_dir / "SKILL.md", SKILL_TEMPLATE.format(name=args.name, description=args.description, title=title))
    write_new(args.skill_dir / "references" / "pipeline-gates.md", "# Pipeline Gates\n\nDefine inversion, stage, confirmation, and final quality gates.\n")
    write_new(args.skill_dir / "references" / "output-format.md", "# Output Format\n\nDefine stable style and required fields.\n")
    write_new(args.skill_dir / "assets" / "templates" / "final-report.md", "# Final Report Template\n\n**当前状态**\n\n<status>\n")
    print(f"created {args.skill_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
