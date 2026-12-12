#!/usr/bin/env python3
"""Record and compare anonymized, local skill evaluation evidence."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3

FIELDS = ("skill", "version", "project", "case", "criteria", "phase", "result", "evidence", "time")


def fingerprint(path, *, require_content=False):
    if not path.is_file():
        raise ValueError("expected an existing evidence or criteria file")
    with path.open("rb") as source:
        if require_content:
            if not any(chunk.strip() for chunk in iter(lambda: source.read(65536), b"")):
                raise ValueError("criteria and evidence must contain non-whitespace content")
            source.seek(0)
        return hashlib.file_digest(source, "sha256").hexdigest()


def raise_walk_error(error):
    raise error


def skill_version(root):
    root = root.resolve()
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", root.name):
        raise ValueError("expected a Skill directory named in kebab-case")
    entry = root / "SKILL.md"
    if entry.is_symlink() or not entry.is_file():
        raise ValueError("expected a local SKILL.md")
    digest = hashlib.sha256()
    for current, dirs, files in os.walk(root, onerror=raise_walk_error):
        folder = Path(current)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and
                         d not in {"__pycache__", "node_modules"} and not (folder / d).is_symlink()
                         and (folder / d).resolve().is_relative_to(root))
        for name in sorted(files):
            file = folder / name
            if name.startswith(".") or name.endswith((".pyc", ".pyo", ".log")) or file.is_symlink():
                continue
            if file.resolve().is_relative_to(root) and file.is_file():
                digest.update(file.relative_to(root).as_posix().encode("utf-8") + b"\0")
                digest.update(bytes.fromhex(fingerprint(file)))
    return root.name, digest.hexdigest()


def alias(value):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", value):
        raise argparse.ArgumentTypeError("use an anonymized alias of up to 40 letters, digits or hyphens")
    return value


def summarize(records):
    cases = {}
    for record in records:
        skill, project, case, criteria = key = tuple(record[k] for k in ("skill", "project", "case", "criteria"))
        group = cases.setdefault(key, dict(skill=skill, project=project, case=case, criteria=criteria, records=[]))
        group["records"].append(record)
    for group in cases.values():
        state, baseline, candidate = "observed", None, None
        baseline_reproduced = False
        for record in group["records"]:
            phase, result, version = (record[k] for k in ("phase", "result", "version"))
            if phase in ("observe", "followup") and result == "fail":
                state, baseline, candidate = "needs_change", version, None
                baseline_reproduced = False
            elif phase == "replay" and baseline == version:
                if result == "fail":
                    baseline_reproduced = True
                elif result == "pass":
                    baseline_reproduced = False
                    state, candidate = "needs_change", None
            elif phase == "replay" and baseline_reproduced:
                if result == "pass" and (state != "verified" or version != candidate):
                    state, candidate = "needs_followup", version
                elif result == "fail":
                    state, candidate = "needs_change", version
            elif phase == "followup" and result == "pass" and state == "needs_followup" and version == candidate:
                state = "verified"
        group.update(state=state, baseline=baseline, baseline_reproduced=baseline_reproduced,
                     candidate=candidate)
    return {"cases": list(cases.values())}


def record(args, path):
    skill, version = skill_version(args.skill_dir)
    criteria = fingerprint(args.criteria, require_content=True)
    evidence = fingerprint(args.evidence, require_content=True)
    if criteria == evidence:
        raise ValueError("the criteria and evidence files must contain different material")
    data = (skill, version, args.project, args.case, criteria, args.phase, args.result, evidence)
    if path.resolve().is_relative_to(args.skill_dir.resolve()):
        raise ValueError("keep the evidence store outside the Skill directory")
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS records (
            skill TEXT, version TEXT, project TEXT, "case" TEXT, criteria TEXT,
            phase TEXT, result TEXT, evidence TEXT, time TEXT,
            UNIQUE(skill, project, "case", evidence))""")
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            'SELECT * FROM records WHERE skill=? AND project=? AND "case"=? AND evidence=?',
            (skill, args.project, args.case, evidence),
        ).fetchone()
        if existing:
            if existing[:-1] != data:
                raise ValueError("this case already used that evidence for a different record")
            return dict(zip(FIELDS, existing))
        row = (*data, datetime.now(timezone.utc).isoformat())
        db.execute("INSERT INTO records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", row)
        return dict(zip(FIELDS, row))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("record")
    create.add_argument("--skill-dir", type=Path, required=True)
    create.add_argument("--project", type=alias, required=True)
    create.add_argument("--case", type=alias, required=True)
    create.add_argument("--criteria", type=Path, required=True)
    create.add_argument("--phase", choices=("observe", "replay", "followup"), required=True)
    create.add_argument("--result", choices=("pass", "fail", "unknown"), required=True)
    create.add_argument("--evidence", type=Path, required=True)
    commands.add_parser("status")
    args = parser.parse_args()
    state_root = os.environ.get("AGENT_CONTEXT_HOME")
    path = (Path(state_root) if state_root else Path.home() / ".agents") / "skill-evolution" / "evidence.sqlite3"
    try:
        if args.command == "record":
            value = record(args, path)
        elif path.exists():
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                rows = db.execute("SELECT * FROM records ORDER BY rowid")
                value = summarize(dict(zip(FIELDS, row)) for row in rows)
        else:
            value = {"cases": []}
    except ValueError as error:
        parser.exit(1, f"error: {error}\n")
    except (OSError, sqlite3.Error):
        parser.exit(1, "error: could not read evidence or access the local evidence store\n")
    print(json.dumps(value, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
