"""Fixture names shared by the two catalog versions during migration."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = [line.split("\t") for line in (ROOT / "scripts/skill-names.tsv").read_text(encoding="utf-8").splitlines()]
CURRENT = {old: new if (ROOT / "skills" / category / new / "SKILL.md").is_file() else old
           for category, old, new in MIGRATIONS}
