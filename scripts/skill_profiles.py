#!/usr/bin/env python3
"""List skill profiles and optionally verify a flat client directory without changing it."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import runpy

import yaml


ROOT = Path(__file__).resolve().parents[1]
PROFILES: dict[str, tuple[str, ...]] = {
    "personal": ("requirements-clarifier", "workplace-writer"),
    "engineering": ("bug-diagnostician", "test-first-developer", "design-reviewer",
                    "complexity-reviewer", "semantic-decision-optimizer",
                    "worktree-change-classifier", "technical-proposal-writer"),
    "coordination": ("session-coordinator", "worktree-coordinator"),
    "frontend": ("js-ts-reviewer", "web-performance-optimizer", "ui-screenshot-comparator"),
    "governance": ("engineering-controls-auditor", "quality-assurance-coordinator", "open-source-maintainer"),
    "manual-git": ("fast-forward-synchronizer", "single-commit-rebaser"),
    "maintainer": ("custom-skill-creator", "skill-evaluator"),
}

# Contracts land before the skill PR. Once either entry exists, require the pair.
DIAGRAM_SKILLS = ("svg-diagram-creator", "excalidraw-diagram-creator")
if any((ROOT / "skills/writing" / name / "SKILL.md").is_file() for name in DIAGRAM_SKILLS):
    PROFILES["engineering"] += DIAGRAM_SKILLS

if (ROOT / "skills/engineering/agent-dispatch-coordinator/SKILL.md").is_file():
    PROFILES["coordination"] += ("agent-dispatch-coordinator",)


def catalog(root):
    counts = Counter(name for group in PROFILES.values() for name in group)
    duplicates = sorted(name for name, count in counts.items() if count > 1)
    if duplicates:
        raise ValueError(f"duplicate profile assignments: {duplicates}")
    entries = {}
    for file in sorted((root / "skills").glob("*/*/SKILL.md")):
        name = file.parent.name
        if name in entries:
            raise ValueError(f"duplicate catalog entry: {name}")
        header = re.match(r"\A---[ \t]*\n(.*?)^---[ \t]*$", file.read_text(encoding="utf-8"), re.M | re.S)
        meta = yaml.safe_load(header[1]) if header else None
        if not isinstance(meta, dict) or meta.get("name") != name:
            raise ValueError(f"invalid skill metadata in {file}")
        description = meta.get("description")
        if not isinstance(description, str) or not description.strip():
            raise ValueError(f"invalid description in {file}")
        explicit = meta.get("disable-model-invocation", False)
        if explicit is not (name in PROFILES["manual-git"]):
            raise ValueError(f"{name}: disable-model-invocation must match manual-git membership")
        entries[name] = dict(source=file.parent.relative_to(root).as_posix(),
                             description_chars=len(description), explicit_only=explicit)
    if entries.keys() != counts.keys():
        raise ValueError(f"unassigned skills: {sorted(entries.keys() - counts.keys())}, "
                         f"missing skills: {sorted(counts.keys() - entries.keys())}")
    return entries


def declared_name(file):
    # Foreign skills may use other frontmatter dialects. Only inspect a local
    # YAML header; do not evaluate helpers from other installed packages.
    with file.open("r", encoding="utf-8-sig", errors="replace") as stream:
        if stream.readline().strip() != "---":
            return None
        lines = []
        for line in stream:
            if line.rstrip() == "---":
                try:
                    meta = yaml.safe_load("".join(lines))
                except yaml.YAMLError:
                    return None
                return meta.get("name") if isinstance(meta, dict) else None
            lines.append(line)
    return None


def report(root, profiles=None, installed=None, exact=False, *, skill_names=None):
    if exact and installed is None:
        raise ValueError("--exact requires --installed")
    entries = catalog(root)
    groups = list(dict.fromkeys(profiles or PROFILES))
    requested = set(skill_names or ())
    if requested:
        if profiles:
            raise ValueError("choose either --profile or --skill")
        unknown = requested - entries.keys()
        if unknown:
            raise ValueError(f"unknown skills: {sorted(unknown)}")
        groups = [group for group in groups if requested.intersection(PROFILES[group])]
    # Only load the trusted implementation next to this script, never a client copy.
    version = runpy.run_path(str(ROOT / "skills/meta/skill-evaluator/scripts/evidence.py"))["skill_version"]
    skills, errors = [], []
    for group in groups:
        for name in PROFILES[group]:
            if requested and name not in requested:
                continue
            entry = entries[name]
            expected = version(root / entry["source"])
            skills.append(dict(profile=group, name=name, **entry, version=expected[1]))
            if installed is not None:
                target = installed / name
                if not (target / "SKILL.md").is_file():
                    errors.append(f"{name}: missing")
                elif version(target) != expected:
                    errors.append(f"{name}: version mismatch")
    if exact:
        # Old copied installations can remain active under the original name.
        migrations = (ROOT / "scripts/skill-names.tsv").read_text(encoding="utf-8").splitlines()
        known = set(entries)
        for line in migrations:
            _, old, new = line.split("\t")
            if new in entries:
                known.add(old)
        selected = {skill["name"] for skill in skills}
        for folder in sorted(installed.iterdir()) if installed.is_dir() else ():
            file = folder / "SKILL.md"
            if not file.is_file() or folder.name in selected:
                continue
            name = folder.name if folder.name in known else declared_name(file)
            if isinstance(name, str) and name in known:
                errors.append(f"{name}: unexpected skill in {folder.name}")
    if errors:
        raise ValueError(", ".join(errors))
    return dict(profiles=groups, count=len(skills), skills=skills,
                description_chars=sum(s["description_chars"] for s in skills),
                installed=str(installed) if installed is not None else None, exact=exact)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--skill", action="append", help="repeat a canonical skill name for a union")
    selection.add_argument("--profile", action="append", choices=PROFILES, help="repeat for a union, default all")
    parser.add_argument("--installed", type=Path, help="compare selected versions with this flat directory")
    parser.add_argument("--exact", action="store_true", help="also reject unselected entries from this catalog")
    args = parser.parse_args()
    try:
        result = report(ROOT, args.profile, args.installed, args.exact, skill_names=args.skill)
    except (ValueError, OSError, yaml.YAMLError) as exc:
        parser.error(str(exc))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
