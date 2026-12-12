#!/usr/bin/env python3
"""Scaffold a portable custom skill directory."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# The installed skill may be linked to a repository that rejects cache files.
if __name__ == "__main__":
    sys.dont_write_bytecode = True
from validate_skill import validate_name

TEMPLATE = Path(__file__).resolve().parents[1] / "assets/templates/SKILL.md.template"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill_dir", type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--description", required=True)
    parser.add_argument("--title")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not validate_name(args.name) or args.name != args.skill_dir.resolve().name:
        raise SystemExit("--name must match a kebab-case target directory of up to 48 characters")
    description = args.description.strip()
    if not 20 <= len(description) <= 600:
        raise SystemExit("--description must contain 20 to 600 characters")
    title = args.title or args.name.replace("-", " ").title()
    if len(title.splitlines()) != 1 or not title.strip():
        raise SystemExit("--title must be a single non-empty line")
    text = TEMPLATE.read_text(encoding="utf-8").format(
        name=json.dumps(args.name), description=json.dumps(description, ensure_ascii=False), title=title,
    )
    try:
        args.skill_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise SystemExit("destination already exists") from None
    (args.skill_dir / "SKILL.md").write_text(text, encoding="utf-8")
    print(f"created draft {args.skill_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
