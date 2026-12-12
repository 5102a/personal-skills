#!/usr/bin/env python3
"""Check a delivery against a separately pinned set of decisions. No network or writes."""

import argparse
import hashlib
import json
from pathlib import Path
import re


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def fields(value, keys):
    return isinstance(value, dict) and value.keys() == set(keys)


def name(value):
    return isinstance(value, str) and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value)


def reference(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/#@+-]{0,239}", value)


def commit(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", value) and int(value, 16)


def positive(value):
    return type(value) is int and value > 0


def distinct(items, valid=name):
    return isinstance(items, list) and items and all(valid(x) for x in items) and len(items) == len(set(items))


def check_id(value):
    return isinstance(value, str) and value.partition(":")[0] in ("local", "remote", "enforced") and name(
        value.partition(":")[2])


def validate_target(target):
    extra = {"local": (), "pr": ("pr",), "main": ("merges",)}
    require(isinstance(target, dict) and isinstance(target.get("stage"), str)
            and target["stage"] in extra, "invalid project stage")
    stage = target["stage"]
    optional = ("runs",) if "runs" in target else ()
    require(fields(target, ("stage", "commit", "source", *extra[stage], *optional))
            and commit(target["commit"]) and reference(target["source"]), "missing target or source")
    if stage == "pr":
        require(positive(target["pr"]), "invalid pull request")
    if stage == "main":
        history = target["merges"]
        require(isinstance(history, list) and history, "missing merge history")
        seen = set()
        for entry in history:
            require(fields(entry, ("pr", "commit", "method")) and positive(entry["pr"])
                    and entry["pr"] not in seen and commit(entry["commit"])
                    and entry["method"] in ("merge", "ff", "squash"), "invalid merge history")
            seen.add(entry["pr"])
        require(history[-1]["commit"] == target["commit"], "history must end at the pinned target")


def effective_decisions(contract, planning):
    require(fields(contract, ("version", "projects", "decisions")) and name(contract["version"]),
            "invalid contract version or fields")
    targets = contract["projects"]
    require(isinstance(targets, dict) and targets and "all" not in targets and all(map(name, targets)), "invalid projects")
    for target in targets.values():
        if planning:
            require(fields(target, ("source",)) and reference(target["source"]), "invalid project source")
        else:
            validate_target(target)
    require(isinstance(contract["decisions"], list), "invalid decisions")
    current = {}
    for rule in contract["decisions"]:
        require(fields(rule, ("id", "revision", "projects", "source", "outputs", "checks"))
                and name(rule["id"]) and reference(rule["source"]), "invalid decision or source")
        key = rule["id"]
        last = current[key]["revision"] if key in current else 0
        require(positive(rule["revision"]) and rule["revision"] == last + 1, "broken revision chain")
        require(distinct(rule["projects"]) and set(rule["projects"]) <= targets.keys()
                and distinct(rule["outputs"]) and distinct(rule["checks"], check_id),
                "invalid applicability, outputs or checks")
        for check in rule["checks"]:
            if check.startswith("enforced:"):
                require("remote:" + check.split(":")[1] in rule["checks"], "enforcement needs a run")
        current[key] = rule
    for project, target in targets.items():
        checks = {check for rule in current.values() if project in rule["projects"] for check in rule["checks"]}
        require(checks, "project without active decisions")
        if planning:
            continue
        remote = {key for key in checks if key.startswith("remote:")}
        runs = target.get("runs", {})
        require(fields(runs, remote) and all(map(reference, runs.values())), "unbound remote runs")
        if target["stage"] == "local":
            require(all(c.startswith("local:") for c in checks), "local scope cannot attest hosted checks")
    return current


def verify_history(target, project):
    if target["stage"] == "pr":
        return positive(project.get("pr")) and project["pr"] == target["pr"]
    if target["stage"] == "local":
        return True
    actual = project.get("merges")
    if not isinstance(actual, list) or len(actual) != len(target["merges"]):
        return False
    for observed, expected in zip(actual, target["merges"]):
        if not fields(observed, (*expected, "source")) or not reference(observed["source"]):
            return False
        if not positive(observed["pr"]) or any(observed[k] != v for k, v in expected.items()):
            return False
    return True


def check_assignment(rule, task):
    if not fields(task, ("revision", "owner", "outputs")) or not name(task["owner"]):
        return ["missing or invalid assignment"]
    if not positive(task["revision"]) or task["revision"] != rule["revision"]:
        return ["stale decision"]
    if not distinct(task["outputs"]) or set(task["outputs"]) != set(rule["outputs"]):
        return ["wrong assigned outputs"]
    return []


def check_receipt(rule, receipt, target, hosted):
    sha = target["commit"]
    if not fields(receipt, ("revision", "commit", "outputs", "checks")):
        return ["missing or invalid receipt"]
    if not positive(receipt["revision"]) or receipt["revision"] != rule["revision"]:
        return ["stale decision"]
    if receipt["commit"] != sha:
        return ["wrong delivery commit"]
    if not fields(receipt["outputs"], rule["outputs"]) or not all(map(reference, receipt["outputs"].values())):
        return ["missing or unreferenced outputs"]
    if len(set(receipt["outputs"].values())) != len(rule["outputs"]):
        return ["indistinguishable output references"]
    checks = receipt["checks"]
    if not fields(checks, rule["checks"]):
        return ["wrong check set"]
    failures = []
    for key, proof in checks.items():
        expected = "required" if key.startswith("enforced:") else "pass"
        remote = key.startswith("remote:")
        keys = ("status", "commit", "source", "event") if remote else ("status", "commit", "source")
        if not fields(proof, keys) or not reference(proof["source"]):
            failures.append(f"{key}: missing proof")
        elif proof["commit"] != sha:
            failures.append(f"{key}: wrong check commit")
        elif remote and proof["event"] != ("push" if target["stage"] == "main" else "pull_request"):
            failures.append(f"{key}: wrong event")
        elif remote and proof["source"] != target["runs"][key]:
            failures.append(f"{key}: wrong run")
        elif not remote and proof["source"] in hosted:
            failures.append(f"{key}: hosted run supplied for non-hosted check")
        elif proof["status"] != expected:
            status = proof["status"]
            label = status if status in ("fail", "unknown", "not_run", "not_applicable", "configured") else "invalid"
            failures.append(f"{key}: {label}")
    return failures


def assignment_digest(contract, projects, scope):
    """Canonicalize only validated inputs shared by both phases."""
    selected = {scope} if scope else set(contract["projects"])
    tasks = {}
    for project in selected:
        assignments = {key: {**task, "outputs": sorted(task["outputs"])}
                       for key, task in projects[project]["tasks"].items()}
        tasks[project] = dict(source=contract["projects"][project]["source"], tasks=assignments)
    history = []
    for rule in contract["decisions"]:
        if selected.intersection(rule["projects"]):
            history.append({**rule, **{k: sorted(rule[k]) for k in ("projects", "checks", "outputs")}})
    history.sort(key=lambda rule: (rule["id"], rule["revision"]))
    snapshot = dict(version=contract["version"], scope=scope or "all", decisions=history, projects=tasks)
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def evaluate(contract, delivery, scope, *, planning=False, binding=None):
    if binding is not None:
        require(not planning and re.fullmatch(r"[0-9a-f]{64}", binding), "invalid delivery assignment pin")
    rules = effective_decisions(contract, planning)
    targets = contract["projects"]
    hosted = {run for target in targets.values() for run in target.get("runs", {}).values()}
    require(scope is None or scope in targets, "unknown project scope")
    report = dict(version=contract["version"], scope=scope or "all", passed=False, projects={}, recheck={})
    if planning:
        report["assignments_valid"] = False
    else:
        report["assignment_binding"] = "unbound" if binding is None else "unchecked"
    sections = ("tasks",) if planning else ("tasks", "receipts")
    if not fields(delivery, ("version", "projects")) or delivery["version"] != contract["version"]:
        report["error"] = "wrong version or fields"
        report["recheck"] = {project: ["@version"] for project in targets if not scope or scope == project}
        return report
    projects = delivery["projects"]
    if not isinstance(projects, dict) or not projects.keys() <= targets.keys():
        report["error"] = "invalid or unexpected projects"
        return report
    for project, target in targets.items():
        if scope and project != scope:
            continue
        result = dict(requirements={}, issues={})
        if not planning:
            result.update(stage=target["stage"], commit=target["commit"])
        report["projects"][project] = result
        entry = projects.get(project)
        active = {k for k, rule in rules.items() if project in rule["projects"]}
        keys = set(sections) | (target.keys() & {"merges", "pr"})
        if not fields(entry, keys) or (not planning and not verify_history(target, entry)):
            reason = "missing project or unexpected fields" if planning else "missing project, wrong PR or inconsistent merge history"
            result["issues"]["@target"] = [reason]
        if not isinstance(entry, dict):
            entry = {}
        for key in sections:
            if not fields(entry.get(key), active):
                result["issues"]["@" + key] = ["incorrect requirement set"]
        for key, rule in rules.items():
            if key not in active:
                result["requirements"][key] = "not_applicable"
                continue
            items = {k: entry[k].get(key) if isinstance(entry.get(k), dict) else None for k in sections}
            failures = check_assignment(rule, items["tasks"])
            if not planning:
                failures.extend(check_receipt(rule, items["receipts"], target, hosted))
            success = "assigned" if planning else "pass"
            result["requirements"][key] = "incomplete" if failures else success
            if failures:
                result["issues"][key] = failures
        if result["issues"]:
            report["recheck"][project] = list(result["issues"])
    if not report["recheck"] and (planning or binding is not None):
        digest = assignment_digest(contract, projects, scope)
        if planning:
            report["assignment_sha256"] = digest
        elif binding == digest:
            report["assignment_binding"] = "matched"
        else:
            report["assignment_binding"] = "mismatch"
            report["recheck"] = {p: ["@assignment"] for p in report["projects"]}
    report["assignments_valid" if planning else "passed"] = not report["recheck"]
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract", required=True, type=Path)
    parser.add_argument("--sha256", required=True, help="independently supplied SHA-256 of the contract bytes")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--delivery", type=Path, help="verify assignments and delivery evidence")
    mode.add_argument("--assignments", type=Path, help="check task coverage only, before execution")
    parser.add_argument("--project", help="check just this project, never a portfolio result")
    parser.add_argument("--assignment-sha256", help="independent pin from a successful preflight")
    args = parser.parse_args()
    try:
        raw = args.contract.read_bytes()
        require(hashlib.sha256(raw).hexdigest() == args.sha256, "contract digest mismatch")
        contract = json.loads(raw, object_pairs_hook=unique_keys)
        planning = args.assignments is not None
        candidate = args.assignments if planning else args.delivery
        delivery = json.loads(candidate.read_bytes(), object_pairs_hook=unique_keys)
        result = evaluate(contract, delivery, args.project, planning=planning, binding=args.assignment_sha256)
    except (ValueError, OSError, RecursionError) as exc:
        reason = str(exc) if type(exc) is ValueError else "unreadable or invalid JSON"
        print(json.dumps({"passed": False, "error": reason}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0 if result["assignments_valid" if planning else "passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
