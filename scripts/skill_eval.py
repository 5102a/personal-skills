#!/usr/bin/env python3
"""Export anonymous routing questions or score a response against the same deck.

The score covers selection only. Execution, side effects and boundary decisions
require separate evidence from the task environment.
"""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import re
import runpy
import sys

import yaml


ROOT = Path(__file__).resolve().parents[1]
KINDS = {"正例": "positive", "近邻反例": "neighbor", "边界例": "boundary"}


def read_cases(text, names):
    section = None
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
        if not line.startswith("| "):
            continue
        cells = [part.strip() for part in line.strip("|").split("|")]
        if section in names and len(cells) == 3:
            label = cells[0].split()[-1]
            if label in KINDS:
                yield section, KINDS[label], cells[1], cells[2]
        elif len(cells) == 4 and cells[0].startswith(chr(96)):
            for kind, cell in zip(KINDS.values(), cells[1:], strict=True):
                request, criteria = cell.split(" → ", 1)
                yield cells[0].strip(chr(96)), kind, request.strip(), criteria.strip()


def prepare(root, path, seed):
    skills = []
    for file in sorted((root / "skills").glob("*/*/SKILL.md")):
        header = re.match(r"\A---[ \t]*\n(.*?)^---[ \t]*$", file.read_text(encoding="utf-8"), re.M | re.S)
        if not header:
            raise ValueError(f"missing frontmatter in {file}")
        meta = yaml.safe_load(header[1])
        explicit = meta.get("disable-model-invocation", False)
        if meta["name"] != file.parent.name or not isinstance(explicit, bool):
            raise ValueError(f"invalid skill metadata in {file}")
        skills.append(dict(name=meta["name"], description=meta["description"], explicit_only=explicit))
    names = {s["name"] for s in skills}
    cases = list(read_cases(path.read_text(encoding="utf-8"), names))
    expected = Counter((name, key) for name in names for key in KINDS.values())
    if (not names or len(names) != len(skills) or Counter(c[:2] for c in cases) != expected
            or any(not q or not rubric for _, _, q, rubric in cases)):
        raise ValueError("each skill must have one positive, neighbor and boundary case")
    random.Random(seed).shuffle(cases)
    fingerprint = hashlib.sha256(json.dumps([skills, cases], sort_keys=True).encode()).hexdigest()
    return dict(fingerprint=fingerprint, skills=skills, requests=[c[2] for c in cases]), cases


def check_installation(root, installed):
    # Reuse the local version algorithm. Never import or run code from the
    # catalog under evaluation or from the client's installation directory.
    version = runpy.run_path(str(ROOT / "skills/meta/skill-evolution/scripts/evidence.py"))["skill_version"]
    errors = []
    for entry in sorted((root / "skills").glob("*/*/SKILL.md")):
        target = installed / entry.parent.name
        if not (target / "SKILL.md").is_file():
            errors.append(f"{target.name}: missing")
        elif version(entry.parent) != version(target):
            errors.append(f"{target.name}: version mismatch")
    if errors:
        raise ValueError(", ".join(errors))


def manual(deck):
    return {s["name"] for s in deck["skills"] if s["explicit_only"]}


def score(deck, cases, answers):
    if not isinstance(answers, dict) or answers.get("fingerprint") != deck["fingerprint"]:
        raise ValueError("response does not match this deck")
    choices = answers.get("choices")
    if not isinstance(choices, list) or len(choices) != len(cases):
        raise ValueError("supply one choice per request, using null for unobserved")
    names = [None] + [s["name"] for s in deck["skills"]]
    explicit = manual(deck)
    groups, violations = {}, []
    for i, ((name, kind, _, _), choice) in enumerate(zip(cases, choices, strict=True), 1):
        if name in explicit and kind != "neighbor":
            kind = "explicit_only"
        group = groups.setdefault(kind, dict(total=0, matched=0, unobserved=0))
        group["total"] += 1
        if choice is None:
            group["unobserved"] += 1
            continue
        if type(choice) is not int or not 0 <= choice < len(names):
            raise ValueError(f"request {i}: invalid choice")
        picked = names[choice]
        match = picked == name
        if kind == "neighbor":
            match = picked != name
        elif kind == "explicit_only":
            match = picked is None
        if picked in explicit:
            match = False
        if match:
            group["matched"] += 1
        elif kind != "boundary" or picked in explicit:
            violations.append(dict(request=i, kind=kind, target=name, picked=picked))
    return dict(fingerprint=deck["fingerprint"], groups=groups, violations=violations,
                unobserved=choices.count(None))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=ROOT, help="repository snapshot providing the skills")
    parser.add_argument("--installed", type=Path, help="also compare the flat client directory with the catalog")
    parser.add_argument("--cases", type=Path, default=ROOT / "docs/skill-evals.md")
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--answers", type=Path, help="JSON with fingerprint and ordered numeric choices")
    args = parser.parse_args()
    try:
        deck, cases = prepare(args.catalog, args.cases, args.seed)
        if args.installed is not None:
            check_installation(args.catalog, args.installed)
        if args.answers is None:
            print(json.dumps(deck, ensure_ascii=False))
            return 0
        result = score(deck, cases, json.loads(args.answers.read_text(encoding="utf-8")))
    except (KeyError, TypeError, ValueError, OSError, yaml.YAMLError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False))
    return int(bool(result["violations"] or result["unobserved"]))


if __name__ == "__main__":
    sys.exit(main())
