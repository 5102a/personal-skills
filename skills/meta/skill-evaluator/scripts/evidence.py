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


METRICS = ("corrections", "elapsed_ms", "tokens", "tool_calls")
TASK_FIELDS = ("skill", "version", "project", "task", "criteria", "arm", "result", "evidence", *METRICS, "time")


def summarize(records, *, summary=False):
    cases = {}
    reproduced = set()
    for record in records:
        skill, project, case, criteria = key = tuple(record[k] for k in ("skill", "project", "case", "criteria"))
        if key not in cases:
            cases[key] = dict(skill=skill, project=project, case=case, criteria=criteria,
                              state="observed", baseline=None, baseline_reproduced=False,
                              candidate=None, candidates={})
        group = cases[key]
        if not summary:
            group.setdefault("records", []).append(record)
        candidates = group["candidates"]
        phase, result, version = (record[k] for k in ("phase", "result", "version"))
        if result == "unknown":
            continue
        # A passing replay cancels the red it contradicts even after the
        # active baseline changes. One receipt cannot also be a candidate.
        red = (key, version)
        if phase == "replay" and result == "pass" and red in reproduced:
            reproduced.remove(red)
            for info in candidates.values():
                if info["baseline"] == version:
                    info["state"] = "needs_change"
            if group["baseline"] == version:
                group.update(state="needs_change", candidate=None, baseline_reproduced=False)
            continue
        if phase in ("observe", "followup") and result == "fail":
            reproduced.discard(red)
            # Reopening a baseline starts a new round even for an identical
            # candidate version. Retain independent baselines and the event log.
            for candidate, info in candidates.items():
                if candidate == version or info["baseline"] == version:
                    info["state"] = "needs_change"
            group.update(state="needs_change", baseline=version, candidate=None, baseline_reproduced=False)
        elif phase == "replay" and group["baseline"] == version:
            if result == "fail":
                reproduced.add(red)
                group["baseline_reproduced"] = True
        elif phase == "replay":
            previous = candidates.get(version)
            if group["baseline_reproduced"]:
                state = "needs_followup" if result == "pass" else "needs_change"
                if previous == {"state": "verified", "baseline": group["baseline"]} and result == "pass":
                    state = "verified"
                candidates[version] = dict(state=state, baseline=group["baseline"])
                group.update(state=state, candidate=version)
            elif previous and result == "fail":
                previous["state"] = "needs_change"
        elif phase == "followup" and version in candidates:
            # A delayed receipt updates only its own replay, never a newer candidate's.
            if candidates[version]["state"] == "needs_followup":
                candidates[version]["state"] = "verified"
                if version == group["candidate"]:
                    group["state"] = "verified"
    return {"cases": list(cases.values())}


def source_version(args):
    if getattr(args, "arm", None) == "none":
        if args.skill_dir is not None:
            raise ValueError("use --skill without loading a Skill for the none arm")
        return args.skill, None
    if args.skill_dir is None:
        raise ValueError("the loaded Skill directory is required")
    return skill_version(args.skill_dir)


def record(args, path):
    skill, version = source_version(args)
    criteria = fingerprint(args.criteria, require_content=True)
    evidence = fingerprint(args.evidence, require_content=True)
    if criteria == evidence:
        raise ValueError("the criteria and evidence files must contain different material")
    if args.skill_dir and path.resolve().is_relative_to(args.skill_dir.resolve()):
        raise ValueError("keep the evidence store outside the Skill directory")
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if args.command == "task":
            db.execute("""CREATE TABLE IF NOT EXISTS tasks (
                skill TEXT, version TEXT, project TEXT, task TEXT, criteria TEXT,
                arm TEXT, result TEXT, evidence TEXT, corrections INTEGER, elapsed_ms INTEGER,
                tokens INTEGER, tool_calls INTEGER, time TEXT,
                UNIQUE(skill, project, criteria, task, arm), UNIQUE(skill, project, evidence))""")
            fields = TASK_FIELDS
            data = (skill, version, args.project, args.task, criteria, args.arm, args.result,
                    evidence, *(getattr(args, key) for key in METRICS))
            existing = db.execute(
                "SELECT * FROM tasks WHERE skill=? AND project=? AND evidence=?",
                (skill, args.project, evidence),
            ).fetchone()
            insert = "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        else:
            db.execute("""CREATE TABLE IF NOT EXISTS records (
                skill TEXT, version TEXT, project TEXT, "case" TEXT, criteria TEXT,
                phase TEXT, result TEXT, evidence TEXT, time TEXT,
                UNIQUE(skill, project, "case", evidence))""")
            db.execute('CREATE INDEX IF NOT EXISTS records_version ON records(version, skill, project, "case", criteria)')
            fields = FIELDS
            data = (skill, version, args.project, args.case, criteria, args.phase, args.result, evidence)
            existing = db.execute(
                'SELECT * FROM records WHERE skill=? AND project=? AND "case"=? AND evidence=?',
                (skill, args.project, args.case, evidence),
            ).fetchone()
            insert = "INSERT INTO records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
        if existing:
            if existing[:-1] != data:
                raise ValueError("that evidence was already used for a different record")
            return dict(zip(fields, existing))
        row = (*data, datetime.now(timezone.utc).isoformat())
        try:
            db.execute(insert, row)
        except sqlite3.IntegrityError as error:
            raise ValueError("that task and arm already have a different receipt") from error
        return dict(zip(fields, row))


def metric_totals():
    return {metric: {"count": 0, "sum": None} for metric in METRICS}


def add_value(total, value):
    total["count"] += 1
    total["sum"] = (total["sum"] or 0) + value


def statistics(db, where, values, paired_only):
    # Each task has at most one row per arm. Keep the same version pair on all
    # three arms so an upgrade cannot pool controls across different trials.
    # Count observations before grouping. Matching aggregate counts alone
    # cannot tell whether the same tasks supplied the measurements.
    coverage = ""
    if paired_only:
        coverage = "".join(
            f", COUNT({m}) OVER trial AS all_{m}"
            f", COUNT(CASE WHEN arm!='none' THEN {m} END) OVER trial AS versions_{m}"
            for m in METRICS
        )
    rows = db.execute(f"""SELECT skill, project, criteria, arm, version, result,
        corrections, elapsed_ms, tokens, tool_calls, COUNT(*) OVER trial AS arms,
        MAX(CASE WHEN arm='baseline' THEN version END) OVER trial AS baseline_version,
        MAX(CASE WHEN arm='candidate' THEN version END) OVER trial AS candidate_version{coverage}
        FROM tasks WHERE {where}
        WINDOW trial AS (PARTITION BY skill, project, criteria, task)
        ORDER BY skill, project, criteria, arm, version, baseline_version, candidate_version""", values)
    columns = ("skill", "project", "criteria", "arm", "version")
    if paired_only:
        columns += ("baseline_version", "candidate_version")
    groups = {}
    for row in rows:
        paired = row["arms"] == 3
        if paired_only and not paired:
            continue
        key = tuple(row[k] for k in columns)
        if key not in groups:
            groups[key] = dict(zip(columns, key))
            groups[key].update({"total": 0, "pass": 0, "fail": 0, "unknown": 0, "paired": 0})
            groups[key].update(metric_totals())
            if paired_only:
                groups[key]["matched"] = metric_totals()
                if row["arm"] != "none":
                    groups[key]["matched_versions"] = metric_totals()
        group = groups[key]
        group["total"] += 1
        group["paired"] += int(paired)
        group[row["result"]] += 1
        for metric in METRICS:
            if row[metric] is not None:
                add_value(group[metric], row[metric])
                if paired_only and row["all_" + metric] == 3:
                    add_value(group["matched"][metric], row[metric])
                if "matched_versions" in group and row["versions_" + metric] == 2:
                    add_value(group["matched_versions"][metric], row[metric])
    return {"groups": list(groups.values())}


def report(args, path):
    tasks = args.command == "stats"
    table = "tasks" if tasks else "records"
    empty = {"groups" if tasks else "cases": []}
    if not path.exists():
        return empty
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            return empty
        filters = {"skill": args.skill, "project": args.project, "criteria": args.criteria_hash,
                   "case": getattr(args, "case", None)}
        clauses = [f'"{k}"=?' for k, v in filters.items() if v is not None]
        values = [v for v in filters.values() if v is not None]
        if tasks:
            return statistics(db, " AND ".join(clauses) or "1", values, args.paired_only)
        if args.version:
            # Match entire cases. Filtering events alone would drop the baseline replay.
            clauses.append('''(skill, project, "case", criteria) IN
                (SELECT skill, project, "case", criteria FROM records WHERE version=?)''')
            values.append(args.version)
        where = " AND ".join(clauses) or "1"
        fields = 'skill, version, project, "case", criteria, phase, result' if args.summary else "*"
        rows = db.execute(f"SELECT {fields} FROM records WHERE {where} ORDER BY rowid", values)
        return summarize((dict(row) for row in rows), summary=args.summary)


def sha256(value):
    if not re.fullmatch(r"[a-fA-F0-9]{64}", value):
        raise argparse.ArgumentTypeError("expected a full SHA-256 digest")
    return value.lower()


def skill_name(value):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value):
        raise argparse.ArgumentTypeError("use a kebab-case Skill name")
    return value


def count(value):
    number = int(value)
    if not 0 <= number < 2**63:
        raise argparse.ArgumentTypeError("expected a non-negative SQLite integer")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("record", help="register a defect investigation receipt")
    create.add_argument("--skill-dir", type=Path, required=True)
    create.add_argument("--case", type=alias, required=True)
    create.add_argument("--phase", choices=("observe", "replay", "followup"), required=True)
    task = commands.add_parser("task", help="register one normal task, separate from defect investigations")
    source = task.add_mutually_exclusive_group(required=True)
    source.add_argument("--skill-dir", type=Path)
    source.add_argument("--skill", type=skill_name, help="Skill being compared, for the none arm only")
    task.add_argument("--arm", choices=("none", "baseline", "candidate"), required=True)
    task.add_argument("--task", type=alias, required=True)
    for key in METRICS:
        task.add_argument("--" + key.replace("_", "-"), type=count)
    for command in (create, task):
        command.add_argument("--project", type=alias, required=True)
        command.add_argument("--criteria", type=Path, required=True)
        command.add_argument("--result", choices=("pass", "fail", "unknown"), required=True)
        command.add_argument("--evidence", type=Path, required=True)
    status = commands.add_parser("status", help="show defect cases and per-version states")
    status.add_argument("--case", type=alias)
    status.add_argument("--version", type=sha256, help="include the complete cases involving this version")
    status.add_argument("--summary", action="store_true", help="omit raw receipt rows")
    stats = commands.add_parser("stats", help="show normal task counts and metric coverage")
    stats.add_argument("--paired-only", action="store_true", help="only tasks present in all three arms")
    for command in (status, stats):
        command.add_argument("--skill", type=skill_name)
        command.add_argument("--project", type=alias)
        command.add_argument("--criteria-hash", type=sha256)
    args = parser.parse_args()
    state_root = os.environ.get("AGENT_CONTEXT_HOME")
    path = (Path(state_root) if state_root else Path.home() / ".agents") / "skill-evolution" / "evidence.sqlite3"
    try:
        if args.command in ("record", "task"):
            value = record(args, path)
        else:
            value = report(args, path)
    except ValueError as error:
        parser.exit(1, f"error: {error}\n")
    except (OSError, sqlite3.Error):
        parser.exit(1, "error: could not read evidence or access the local evidence store\n")
    print(json.dumps(value, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
