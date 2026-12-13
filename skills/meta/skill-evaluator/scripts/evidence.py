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
EFFORT = ("rework_rounds", "scope_changes", "interventions", "cost_nanousd")
MEASURES = (*METRICS, *EFFORT, "unattended_pass")
TASK_FIELDS = ("skill", "version", "project", "task", "criteria", "arm", "result", "evidence", *METRICS, "time")


def summarize(records, *, summary=False):
    cases = {}
    reproduced = set()
    for record in records:
        skill, project, case, criteria = key = tuple(record[k] for k in ("skill", "project", "case", "criteria"))
        if key not in cases:
            cases[key] = dict(skill=skill, project=project, case=case, criteria=criteria,
                              state="observed", baseline=None, baseline_reproduced=False,
                              candidate=None, candidates={}, field={})
        group = cases[key]
        if not summary:
            group.setdefault("records", []).append(record)
        candidates = group["candidates"]
        phase, result, version = (record[k] for k in ("phase", "result", "version"))
        # Only count live evidence while this version has a valid green replay.
        # The first field failure reopens a case but is not a recurrence of a verified fix.
        state = candidates.get(version, {}).get("state")
        if state in ("needs_followup", "verified") and (
            phase == "followup" or (phase == "observe" and result == "fail")
        ):
            field = group["field"].setdefault(version, {
                "pass": 0, "fail": 0, "unknown": 0, "rechecks": 0, "recurrences": 0,
            })
            field[result] += 1
            if state == "verified" and result != "unknown":
                field["rechecks"] += 1
                field["recurrences"] += int(result == "fail")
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


OWNERS = ("skill", "project", "environment", "authorization", "unknown")
OBS_FIELDS = ("skill", "version", "project", "case", "criteria", "kind", "trigger", "cause",
              "owner", "priority", "recheck", "evidence", "time")


def has_table(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()


def check_receipt(db, skill, evidence, *, lead=False):
    # Called under BEGIN IMMEDIATE after exact retries have returned. A lead
    # may be shared across observations, never spent as independent evidence.
    for table in ("tasks", "records", "observations"):
        if not has_table(db, table) or (lead and table == "observations"):
            continue
        query = f"SELECT 1 FROM {table} WHERE skill=? AND evidence=?"
        if lead and table == "records":
            query += " AND phase IS NOT 'observe'"
        if db.execute(query, (skill, evidence)).fetchone():
            raise ValueError("this receipt cannot be reused for independent evidence")


def observe(db, args, skill, version, criteria, evidence):
    # One atomic write: only an attributed skill failure may open a defect.
    db.execute("""CREATE TABLE IF NOT EXISTS observations (
        skill TEXT, version TEXT, project TEXT, "case" TEXT, criteria TEXT, kind TEXT,
        trigger TEXT, cause TEXT, owner TEXT, priority TEXT, recheck TEXT, evidence TEXT, time TEXT,
        UNIQUE(skill, project, evidence))""")
    data = (skill, version, args.project, args.case, criteria, args.kind, args.trigger,
            args.cause, args.owner, args.priority, args.recheck, evidence)
    key = (skill, args.project, evidence)
    existing = db.execute("SELECT * FROM observations WHERE skill=? AND project=? AND evidence=?", key).fetchone()
    if existing:
        if existing[:-1] != data:
            raise ValueError("conflicting observation for this receipt")
        return dict(zip(OBS_FIELDS, existing))
    if db.execute("SELECT 1 FROM records WHERE skill=? AND project=? AND evidence=?", key).fetchone():
        raise ValueError("cannot relabel existing defect evidence")
    check_receipt(db, skill, evidence, lead=True)
    now = datetime.now(timezone.utc).isoformat()
    db.execute("INSERT INTO observations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (*data, now))
    if args.owner == "skill":
        db.execute("INSERT INTO records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (*data[:5], "observe", "fail", evidence, now))
    return dict(zip(OBS_FIELDS, (*data, now)))


def review(db, args):
    # Select the latest attribution before filtering; older classifications
    # must not return as current just because a filter matches them.
    rows = db.execute("""SELECT * FROM (
        SELECT *, ROW_NUMBER() OVER (
            PARTITION BY skill, project, "case", criteria ORDER BY rowid DESC
        ) AS position FROM observations
    ) WHERE position=1 ORDER BY CASE priority WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END,
        cause, skill, project, "case", criteria""")
    items = []
    for row in rows:
        if any(value is not None and row[field] != value for field, value in (
            ("cause", args.cause), ("owner", args.owner), ("skill", args.skill),
            ("project", args.project), ("case", args.case), ("criteria", args.criteria_hash),
        )):
            continue
        item = {field: row[field] for field in OBS_FIELDS}
        item["state"] = "unresolved" if row["owner"] == "unknown" else "external"
        if row["owner"] == "skill":
            # Validate the specific receipt, then replay the *whole* case.
            # Earlier baselines still own dependencies after a new observation.
            anchor = db.execute("""SELECT 1 FROM records WHERE skill=:skill AND project=:project
                AND "case"=:case AND criteria=:criteria AND version=:version AND evidence=:evidence
                AND phase='observe' AND result='fail'""", item).fetchone()
            if not anchor:
                raise ValueError("missing observation anchor")
            events = db.execute("""SELECT * FROM records
                WHERE skill=:skill AND project=:project AND "case"=:case AND criteria=:criteria
                ORDER BY rowid""", item)
            case, = summarize(events, summary=True)["cases"]
            item.update(state=case["state"], baseline=case["baseline"], candidate=case["candidate"])
        if args.state is None or item["state"] == args.state:
            items.append(item)
    return {"observations": items}


def task_effort(db, key, values, *, retry):
    # Keep the original positional tasks schema readable and writable by older clients.
    if retry:
        saved = None
        if has_table(db, "task_effort"):
            saved = db.execute("""SELECT rework_rounds, scope_changes, interventions, cost_nanousd
                FROM task_effort WHERE skill=? AND project=? AND evidence=?""", key).fetchone()
        if values != (saved or (None,) * len(EFFORT)):
            raise ValueError("that receipt already has different measurements")
    elif any(value is not None for value in values):
        db.execute("""CREATE TABLE IF NOT EXISTS task_effort (
            skill TEXT, project TEXT, evidence TEXT, rework_rounds INTEGER, scope_changes INTEGER,
            interventions INTEGER, cost_nanousd INTEGER, PRIMARY KEY(skill, project, evidence))""")
        db.execute("INSERT INTO task_effort VALUES (?, ?, ?, ?, ?, ?, ?)", (*key, *values))
    return {name: value for name, value in zip(EFFORT, values) if value is not None}


def record(args, path):
    skill, version = source_version(args)
    if args.expected_version is not None and version != args.expected_version:
        raise ValueError("expected version does not match the Skill directory")
    if args.command == "task" and args.interventions is not None:
        if args.interventions < max(args.corrections or 0, args.scope_changes or 0):
            raise ValueError("interventions must include user corrections and scope changes")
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
            if args.command == "observe":
                return observe(db, args, skill, version, criteria, evidence)
            if has_table(db, "observations") and db.execute(
                "SELECT 1 FROM observations WHERE skill=? AND project=? AND evidence=?",
                (skill, args.project, evidence),
            ).fetchone():
                raise ValueError("receipt already used for an observation")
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
            row = existing
        else:
            check_receipt(db, skill, evidence, lead=args.command == "record" and args.phase == "observe")
            row = (*data, datetime.now(timezone.utc).isoformat())
            try:
                db.execute(insert, row)
            except sqlite3.IntegrityError as error:
                raise ValueError("that task and arm already have a different receipt") from error
        result = dict(zip(fields, row))
        if args.command == "task":
            values = tuple(getattr(args, key) for key in EFFORT)
            result.update(task_effort(db, (skill, args.project, evidence), values, retry=existing is not None))
        return result


def metric_totals():
    return {metric: {"count": 0, "sum": None} for metric in MEASURES}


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
            for m in MEASURES
        )
    if has_table(db, "task_effort"):
        effort = ", ".join(EFFORT)
        join = "LEFT JOIN task_effort USING (skill, project, evidence)"
    else:
        effort = ", ".join(f"NULL AS {key}" for key in EFFORT)
        join = ""
    rows = db.execute(f"""WITH samples AS (
        SELECT tasks.*, {effort} FROM tasks {join} WHERE {where}
    ), measured AS (
        SELECT *, CASE WHEN interventions IS NOT NULL AND result != 'unknown'
            THEN result = 'pass' AND interventions = 0 END AS unattended_pass FROM samples
    )
    SELECT *, COUNT(*) OVER trial AS arms,
        MAX(CASE WHEN arm='baseline' THEN version END) OVER trial AS baseline_version,
        MAX(CASE WHEN arm='candidate' THEN version END) OVER trial AS candidate_version{coverage}
        FROM measured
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
        for metric in MEASURES:
            if row[metric] is not None:
                add_value(group[metric], row[metric])
                if paired_only and row["all_" + metric] == 3:
                    add_value(group["matched"][metric], row[metric])
                if "matched_versions" in group and row["versions_" + metric] == 2:
                    add_value(group["matched_versions"][metric], row[metric])
    return {"groups": list(groups.values())}


def report(args, path):
    tasks = args.command == "stats"
    table, key = {"stats": ("tasks", "groups"), "status": ("records", "cases"),
                  "review": ("observations", "observations")}[args.command]
    empty = {key: []}
    if not path.exists():
        return empty
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        if not has_table(db, table):
            return empty
        if args.command == "review":
            return review(db, args)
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
    observation = commands.add_parser("observe", help="register a redacted finding and its attribution")
    observation.add_argument("--skill-dir", type=Path, required=True)
    observation.add_argument("--case", type=alias, required=True)
    observation.add_argument("--kind", choices=("miss", "false-positive", "overreach", "rework", "other"),
                             required=True)
    observation.add_argument("--trigger", choices=("explicit", "automatic", "unknown"), default="unknown")
    observation.add_argument("--cause", type=alias, required=True)
    observation.add_argument("--owner", choices=OWNERS, default="unknown")
    observation.add_argument("--priority", choices=("high", "normal", "low"), default="normal")
    observation.add_argument("--recheck", type=alias, required=True)
    pending = commands.add_parser("review", help="find the latest attribution and follow-up state per case")
    pending.add_argument("--owner", choices=OWNERS)
    pending.add_argument("--cause", type=alias)
    pending.add_argument("--case", type=alias)
    pending.add_argument("--state", choices=("unresolved", "external", "needs_change", "needs_followup", "verified"))
    task = commands.add_parser("task", help="register one normal task, separate from defect investigations")
    source = task.add_mutually_exclusive_group(required=True)
    source.add_argument("--skill-dir", type=Path)
    source.add_argument("--skill", type=skill_name, help="Skill being compared, for the none arm only")
    task.add_argument("--arm", choices=("none", "baseline", "candidate"), required=True)
    task.add_argument("--task", type=alias, required=True)
    for key in (*METRICS, *EFFORT):
        task.add_argument("--" + key.replace("_", "-"), type=count)
    for command in (create, task, observation):
        command.add_argument("--expected-version", type=sha256, help="verify the frozen Skill directory SHA-256")
        command.add_argument("--project", type=alias, required=True)
        command.add_argument("--criteria", type=Path, required=True)
        if command is not observation:
            command.add_argument("--result", choices=("pass", "fail", "unknown"), required=True)
        command.add_argument("--evidence", type=Path, required=True)
    status = commands.add_parser("status", help="show defect cases and per-version states")
    status.add_argument("--case", type=alias)
    status.add_argument("--version", type=sha256, help="include the complete cases involving this version")
    status.add_argument("--summary", action="store_true", help="omit raw receipt rows")
    stats = commands.add_parser("stats", help="show normal task counts and metric coverage")
    stats.add_argument("--paired-only", action="store_true", help="only tasks present in all three arms")
    for command in (status, stats, pending):
        command.add_argument("--skill", type=skill_name)
        command.add_argument("--project", type=alias)
        command.add_argument("--criteria-hash", type=sha256)
    args = parser.parse_args()
    state_root = os.environ.get("AGENT_CONTEXT_HOME")
    path = (Path(state_root) if state_root else Path.home() / ".agents") / "skill-evolution" / "evidence.sqlite3"
    try:
        if args.command in ("record", "task", "observe"):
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
