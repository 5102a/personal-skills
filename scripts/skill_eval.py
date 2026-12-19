#!/usr/bin/env python3
"""Export anonymous routing questions or score a response against the same deck.

The score covers selection only. Execution, side effects and boundary decisions
require separate evidence from the task environment.
"""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import random
import re
import runpy
import subprocess
import sys

import yaml


ROOT = Path(__file__).resolve().parents[1]
KINDS = {"正例": "positive", "近邻反例": "neighbor", "边界例": "boundary"}
MANIFEST_SCHEMA = 1
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")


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


def skill_version_tool():
    return runpy.run_path(str(ROOT / "skills/meta/skill-evaluator/scripts/evidence.py"))["skill_version"]


def skill_versions(root):
    version = skill_version_tool()
    return {entry.parent.name: version(entry.parent)[1]
            for entry in sorted((root / "skills").glob("*/*/SKILL.md"))}


def worktree_status(root):
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(root), "status", "--porcelain", "--untracked-files=all"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=env, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return bool(result.stdout.strip())


def git_head(root):
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(root), "rev-parse", "--verify", "HEAD"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=env, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    value = result.stdout.strip()
    return value if result.returncode == 0 and COMMIT_RE.fullmatch(value) else None


def file_sha256(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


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
    dirty = worktree_status(root)
    warnings = []
    if dirty is True:
        warnings.append("worktree is dirty; manifest require_clean checks will fail until changes are committed")
    elif dirty is None:
        warnings.append("worktree status is unavailable; clean-tree verification could not be established")
    deck = dict(
        fingerprint=fingerprint,
        skills=skills,
        requests=[c[2] for c in cases],
        skill_versions=skill_versions(root),
        worktree_dirty=dirty,
        warnings=warnings,
    )
    return deck, cases


def check_installation(root, installed):
    # Reuse the local version algorithm. Never import or run code from the
    # catalog under evaluation or from the client's installation directory.
    version = runpy.run_path(str(ROOT / "skills/meta/skill-evaluator/scripts/evidence.py"))["skill_version"]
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


def validate_mode(mode, neighbor_strict, strict_boundary):
    if not isinstance(neighbor_strict, bool) or not isinstance(strict_boundary, bool):
        raise ValueError("neighbor_strict and strict_boundary must be boolean")
    if mode is not None and (not isinstance(mode, str) or not mode.strip()):
        raise ValueError("mode must be a non-empty string")
    flags = [name for name, enabled in (("neighbor_strict", neighbor_strict),
                                         ("strict_boundary", strict_boundary)) if enabled]
    derived_mode = "+".join(flags) if flags else "compat"
    if mode is not None and mode != derived_mode:
        raise ValueError(f"mode {mode!r} conflicts with strict flags; expected {derived_mode!r}")
    return derived_mode


def read_manifest(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or type(data.get("schema")) is not int
            or data["schema"] != MANIFEST_SCHEMA):
        raise ValueError("cases manifest must be a JSON object with schema 1")
    for key in ("fingerprint", "cases_sha256"):
        value = data.get(key)
        if not isinstance(value, str) or not SHA256_RE.fullmatch(value):
            raise ValueError(f"cases manifest {key} must be a SHA-256 hex digest")
    versions = data.get("skill_versions")
    if not isinstance(versions, dict) or not versions:
        raise ValueError("cases manifest must pin skill_versions")
    for name, value in versions.items():
        if (not isinstance(name, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)
                or not isinstance(value, str) or not SHA256_RE.fullmatch(value)):
            raise ValueError("cases manifest skill_versions must map skill names to SHA-256 digests")
    if "source_commit" in data and data["source_commit"] is not None:
        value = data["source_commit"]
        if not isinstance(value, str) or not COMMIT_RE.fullmatch(value):
            raise ValueError("cases manifest source_commit must be a 40-character lowercase commit SHA")
    if "require_clean" in data and not isinstance(data["require_clean"], bool):
        raise ValueError("cases manifest require_clean must be boolean")
    neighbors = data.get("neighbor_alternatives", {})
    if not isinstance(neighbors, dict):
        raise ValueError("cases manifest neighbor_alternatives must be an object")
    for target, alternatives in neighbors.items():
        if (not isinstance(target, str) or not isinstance(alternatives, list)
                or any(not isinstance(item, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", item)
                       for item in alternatives)):
            raise ValueError("cases manifest neighbor_alternatives must map targets to skill-name lists")
    return data


def check_manifest(root, cases_path, deck, manifest):
    if manifest["fingerprint"] != deck["fingerprint"]:
        raise ValueError("cases manifest fingerprint does not match this deck")
    if manifest["cases_sha256"] != file_sha256(cases_path):
        raise ValueError("cases manifest cases_sha256 does not match the cases file")
    if manifest["skill_versions"] != deck["skill_versions"]:
        raise ValueError("cases manifest skill_versions do not match the catalog")
    if manifest.get("source_commit") is not None and git_head(root) != manifest["source_commit"]:
        raise ValueError("cases manifest source_commit does not match HEAD")
    if manifest.get("require_clean", True):
        if deck["worktree_dirty"] is not False:
            raise ValueError("cases manifest requires a clean Git worktree")
    names = {s["name"] for s in deck["skills"]}
    explicit = manual(deck)
    alternatives = {}
    for target, allowed in manifest.get("neighbor_alternatives", {}).items():
        if target not in names:
            raise ValueError(f"cases manifest neighbor_alternatives names unknown target: {target}")
        for alt in allowed:
            if alt not in names:
                raise ValueError(f"cases manifest neighbor_alternatives names unknown skill: {alt}")
            if alt == target:
                raise ValueError(f"cases manifest neighbor_alternatives cannot list target itself: {target}")
            if alt in explicit:
                raise ValueError(f"cases manifest neighbor_alternatives cannot list explicit-only skill: {alt}")
        alternatives[target] = list(allowed)
    return alternatives


def score(deck, cases, answers, *, neighbor_strict=False, strict_boundary=False,
          allowed_neighbors=None, reviewer="unassigned", mode=None):
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("reviewer must be a non-empty identifier")
    mode = validate_mode(mode, neighbor_strict, strict_boundary)
    if not isinstance(answers, dict) or answers.get("fingerprint") != deck["fingerprint"]:
        raise ValueError("response does not match this deck")
    choices = answers.get("choices")
    if not isinstance(choices, list) or len(choices) != len(cases):
        raise ValueError("supply one choice per request, using null for unobserved")
    names = [None] + [s["name"] for s in deck["skills"]]
    known = set(names[1:])
    explicit = manual(deck)
    alternatives = {}
    if allowed_neighbors is None:
        allowed_neighbors = {}
    if not isinstance(allowed_neighbors, dict):
        raise ValueError("allowed_neighbors must be an object")
    for target, allowed in allowed_neighbors.items():
        if target not in known:
            raise ValueError(f"allowed_neighbors names unknown target: {target}")
        if not isinstance(allowed, (list, tuple, set)):
            raise ValueError(f"allowed_neighbors for {target} must be a list")
        for alt in allowed:
            if alt not in known:
                raise ValueError(f"allowed_neighbors names unknown skill: {alt}")
            if alt == target:
                raise ValueError(f"allowed_neighbors cannot list target itself: {target}")
            if alt in explicit:
                raise ValueError(f"allowed_neighbors cannot list explicit-only skill: {alt}")
        alternatives[target] = set(allowed)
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
            if neighbor_strict:
                match = picked is None or picked in alternatives.get(name, set())
            else:
                match = picked != name
        elif kind == "explicit_only":
            match = picked is None
        elif kind == "boundary" and strict_boundary:
            match = picked == name
        if picked in explicit:
            match = False
        if match:
            group["matched"] += 1
        elif kind != "boundary" or strict_boundary or picked in explicit:
            violations.append(dict(request=i, kind=kind, target=name, picked=picked))
    return dict(fingerprint=deck["fingerprint"], groups=groups, violations=violations,
                unobserved=choices.count(None), reviewer=reviewer, mode=mode,
                neighbor_strict=neighbor_strict, strict_boundary=strict_boundary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=ROOT, help="repository snapshot providing the skills")
    parser.add_argument("--installed", type=Path, help="also compare the flat client directory with the catalog")
    parser.add_argument("--cases", type=Path, default=ROOT / "docs/skill-evals.md")
    parser.add_argument("--cases-manifest", type=Path,
                        help="JSON manifest pinning fingerprint, cases hash, skill versions and optional HEAD/clean state")
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--answers", type=Path, help="JSON with fingerprint and ordered numeric choices")
    parser.add_argument("--neighbor-strict", action="store_true",
                        help="require neighbor answers to be 0 or a manifest-approved alternative skill")
    parser.add_argument("--strict-boundary", action="store_true",
                        help="count boundary target misses as violations")
    parser.add_argument("--reviewer", default="unassigned", help="reviewer identifier recorded in the score receipt")
    parser.add_argument("--mode", help="mode label; must match the strict flags (compat, neighbor_strict, strict_boundary, neighbor_strict+strict_boundary)")
    args = parser.parse_args()
    try:
        validate_mode(args.mode, args.neighbor_strict, args.strict_boundary)
        deck, cases = prepare(args.catalog, args.cases, args.seed)
        allowed_neighbors = {}
        if args.cases_manifest is not None:
            manifest = read_manifest(args.cases_manifest)
            allowed_neighbors = check_manifest(args.catalog, args.cases, deck, manifest)
        elif args.neighbor_strict:
            allowed_neighbors = {}
        if args.installed is not None:
            check_installation(args.catalog, args.installed)
        if args.answers is None:
            print(json.dumps(deck))
            return 0
        result = score(
            deck, cases, json.loads(args.answers.read_text(encoding="utf-8")),
            neighbor_strict=args.neighbor_strict, strict_boundary=args.strict_boundary,
            allowed_neighbors=allowed_neighbors, reviewer=args.reviewer, mode=args.mode,
        )
    except (KeyError, TypeError, ValueError, OSError, yaml.YAMLError) as exc:
        parser.error(str(exc))
    print(json.dumps(result))
    return int(bool(result["violations"] or result["unobserved"]))


if __name__ == "__main__":
    sys.exit(main())
