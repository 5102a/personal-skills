"""Fixture names shared by the two catalog versions during migration."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = [line.split("\t") for line in (ROOT / "scripts/skill-names.tsv").read_text(encoding="utf-8").splitlines()]
CURRENT = {old: new if (ROOT / "skills" / category / new / "SKILL.md").is_file() else old
           for category, old, new in MIGRATIONS}

# The evaluation section can land before the dispatch entry point.
DISPATCH = "agent-dispatch-coordinator"
DISPATCH_DIR = ROOT / "skills/engineering" / DISPATCH
WITH_DISPATCH = (DISPATCH_DIR / "SKILL.md").is_file()
EXPECTED_SKILLS = 22 if WITH_DISPATCH else 21
