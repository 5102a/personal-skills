#!/usr/bin/env python3
"""Run paired CLI workloads against two local trees without touching client state."""

import argparse
from datetime import datetime
import hashlib
import json
import math
import os
import re
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]


def scripts_for(tree, current, previous):
    """Resolve each trusted snapshot independently across the catalog rename."""
    folder = Path("skills") / current
    if not (tree / folder).is_dir():
        folder = Path("skills") / previous
    return folder / "scripts"


def ui_scripts(tree):
    return scripts_for(tree, "frontend-qa/ui-screenshot-comparator", "frontend-qa/ui-screenshot-compare")


def invoke(tree, sandbox, args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("GIT_", "SESSION_", "AGENT_"))}
    for key in ("BASH_ENV", "ENV", "CDPATH"):
        env.pop(key, None)
    env.update(HOME=str(sandbox), USERPROFILE=str(sandbox), AGENT_CONTEXT_HOME=sandbox.as_posix(),
               TMPDIR=str(sandbox), TEMP=str(sandbox), TMP=str(sandbox), PYTHONDONTWRITEBYTECODE="1",
               PYTHONUTF8="1", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    started = time.perf_counter_ns()
    proc = subprocess.run(args, cwd=tree, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=120)
    elapsed = (time.perf_counter_ns() - started) / 1e6
    if proc.returncode:
        raise RuntimeError(f"{args[0]} exited {proc.returncode}: {(proc.stderr or proc.stdout)[:500]!r}")
    return elapsed, proc.stdout


def require_fields(data, expected, label, prefix=""):
    fields = {}
    for line in data.decode("utf-8").splitlines():
        if not line.startswith(prefix):
            continue
        key, separator, value = line[len(prefix):].partition(":")
        if not separator:
            continue
        if key in fields:
            raise RuntimeError(f"{label}: duplicate field {key!r}")
        fields[key] = value
    for key, value in expected.items():
        if fields.get(key) != " " + value:
            raise RuntimeError(f"{label}: missing or incorrect {key!r}")
    return fields


def sessions(tree, sandbox, bash, count, now):
    active = sandbox / "project-context/bench/active-sessions"
    active.mkdir(parents=True, exist_ok=True)
    records = {}
    for index in range(count):
        sid = f"s{index:04d}"
        fields = dict(session_id=sid, task=f"check fixture {index}", scope="src/impl", status="in_progress",
                      conflicts="none", next_step="review output", created_at_epoch=now,
                      created_at=time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(now)), updated_at_epoch=now,
                      updated_at=time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(now)), lease_seconds=21600,
                      expires_at_epoch=now + 21600, expires_at=time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(now + 21600)))
        records[sid + ".md"] = ("# Active Session\n\n" + "".join(f"- {k}: {v}\n" for k, v in fields.items())).encode()
    for name, data in records.items():
        (active / name).write_bytes(data)

    scripts = scripts_for(tree, "engineering/session-coordinator", "engineering/session-coordination")

    def call(cmd, *args):
        return invoke(tree, sandbox, [bash, "--noprofile", "--norc", (scripts / cmd).as_posix(), *args])

    def verify():
        if {f.name: f.read_bytes() for f in active.iterdir()} != records:
            raise RuntimeError("session changed or left a temporary file")

    listing, output = call("list_active_sessions.sh", "bench")
    verify()
    header = output.partition(b"\n[")[0]
    listing_fields = require_fields(header, {"project_slug": "bench", "status": "ok" if count else "empty"},
                                    "session listing")
    if listing_fields.get("count") != (f" {count}" if count else None):
        raise RuntimeError("session listing: wrong number of live sessions")
    actual_ids = [line for line in output.splitlines() if line.startswith(b"session_id:")]
    if sorted(actual_ids) != sorted(f"session_id: s{i:04d}".encode() for i in range(count)):
        raise RuntimeError("session listing: wrong session ids")

    own = ("--project", "bench", "--session-id", "probe")
    started_at = int(time.time())
    upsert, created = call("upsert_active_session.sh", *own, "--task", "inspect fixture",
                           "--scope", "README.md", "--next-step", "check result", "--conflicts", "none")
    finished_at = int(time.time())
    require_fields(created, {"project_slug": "bench", "status": "ok"}, "upsert")
    saved = require_fields((active / "probe.md").read_bytes(), {
        "session_id": "probe", "task": "inspect fixture", "status": "in_progress",
        "next_step": "check result", "scope": "README.md", "lease_seconds": "21600", "conflicts": "none",
    }, "saved session", prefix="- ")
    epochs = []
    for key in ("created_at_epoch", "updated_at_epoch", "expires_at_epoch"):
        value = saved.get(key, "")
        if not re.fullmatch(r" [0-9]{1,19}", value) or int(value) >= 2**63:
            raise RuntimeError(f"saved session: missing or incorrect {key!r}")
        epochs.append(int(value))
    created_at, updated_at, expires_at = epochs
    if not started_at <= created_at <= finished_at:
        raise RuntimeError("saved session: creation outside the upsert interval")
    if created_at != updated_at or expires_at != updated_at + 21600:
        raise RuntimeError("saved session: inconsistent timestamps or expiry")
    finish, closed = call("finish_active_session.sh", *own)
    require_fields(closed, {"project_slug": "bench", "status": "ok"}, "finish")
    verify()
    return dict(list_ms=listing, upsert_ms=upsert, finish_ms=finish,
                total_ms=listing + upsert + finish), (output, created, closed)


def make_pair(folder):
    import cv2
    import numpy as np

    image = np.full((900, 1440, 3), 245, np.uint8)
    for row in range(24):
        for col in range(40):
            y, x = row * 32 + 36, col * 11 + 20
            image[y:y + 10, x:x + 4] = 20
    if not cv2.imwrite(str(folder / "ref.png"), image):
        raise OSError("reference encode failed")
    image[36:46, 20:24] = 180
    if not cv2.imwrite(str(folder / "actual.png"), image):
        raise OSError("actual encode failed")


def screenshot(tree, sandbox, candidate):
    dest = sandbox / ("candidate" if candidate else "baseline")
    args = [sys.executable, "-B", str(ui_scripts(tree) / "compare_ui.py"), str(sandbox / "ref.png"), str(sandbox / "actual.png"), "-o", str(dest)]
    elapsed, stdout = invoke(tree, sandbox, args + (["--summary"] if candidate else []))
    raw = (dest / "report.json").read_bytes()
    report, receipt = json.loads(raw), json.loads(stdout)
    if report["report_variant"] != "complete":
        raise RuntimeError("comparison did not complete")
    if candidate:
        if (receipt["report_sha256"] != hashlib.sha256(raw).hexdigest()
                or Path(receipt["report_path"]) != dest / "report.json"
                or receipt["overall_verdict"] != report["overall_verdict"]):
            raise RuntimeError("receipt differs from disk")
    elif receipt != report:
        raise RuntimeError("baseline did not return its full report")
    # Compare both relative names and hashes. Checkouts have different absolute roots.
    for identity in (report["profile"], report["profile"]["metric_registry"]):
        path = Path(identity["path"]).resolve()
        identity["path"] = path.relative_to(tree / ui_scripts(tree).parent).as_posix()
        if identity["sha256"] != hashlib.sha256(path.read_bytes()).hexdigest():
            raise RuntimeError("profile or registry hash mismatch")
    images = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in dest.glob("*.png")}
    if len(images) != 4:
        raise RuntimeError("missing comparison artifacts")
    return dict(total_ms=elapsed, stdout_bytes=len(stdout)), (report, images, (dest / "report.md").read_bytes())


def make_calibration(folder):
    """Two independently drawn shapes, each with a pass and a small color defect."""
    import cv2
    import numpy as np

    cases = []
    for split in ("train", "validation"):
        reference = np.full((180, 320, 3), 245, np.uint8)
        if split == "train":
            cv2.rectangle(reference, (18, 30), (250, 164), (40, 40, 40), 2)
        else:
            cv2.circle(reference, (118, 90), 77, (115, 115, 115), 2)
        actual = reference.copy()
        actual[64:119, 90:139] = 242
        for kind, image in (("pass", reference), ("fail", actual)):
            name = f"{split}-{kind}"
            if not cv2.imwrite(str(folder / f"{name}.png"), image):
                raise OSError("calibration encode failed")
            cases.append(dict(id=name, split=split, expected=kind, source_group=split,
                              reference=f"{split}-pass.png", actual=f"{name}.png"))
    manifest = dict(profile_name="paired", cases=cases,
                    renderer_profile=dict(path=str(ROOT / ui_scripts(ROOT).parent / "assets/templates/profiles/web-web-strict.json"),
                                          schema_version="1.1", profile_name="web-web-strict"))
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def calibrate(tree, sandbox, candidate):
    dest = sandbox / ("candidate" if candidate else "baseline")
    elapsed, stdout = invoke(tree, sandbox, [
        sys.executable, "-B", str(ui_scripts(tree) / "calibrate.py"), "--manifest", str(sandbox / "manifest.json"),
        "--output-dir", str(dest),
    ])
    result = json.loads(stdout)
    if (result != json.loads((dest / "calibration-report.json").read_bytes())
            or result["candidate_count"] != 240 or result["status"] != "complete"):
        raise RuntimeError("unexpected calibration grid or incomplete report")
    profile = result.pop("profile_path")
    if result["accepted"]:
        output = Path(profile)
        if output.parent != dest or json.loads(output.read_bytes())["parameters"] != result["selected"]["parameters"]:
            raise RuntimeError("accepted parameters differ from the selected profile")
    elif profile is not None:
        raise RuntimeError("unexpected profile on rejection")
    return dict(total_ms=elapsed), result


def aggregate(rows):
    summary = {}
    for key in rows[0]:
        values = sorted(row[key] for row in rows)
        summary[key] = {
            "median": round(statistics.median(values), 3),
            "p95": round(values[math.ceil(.95 * len(rows)) - 1], 3) if len(rows) >= 30 else None,
        }
    return summary


CI_CONTRACT = "ci-timing-v1"
CI_MIN_SAMPLES = 30
CI_TARGETS = {"run_to_complete_p95_reduction": 0.25, "dependency_install_p50_reduction": 0.30}
CI_GATE_JOB = "gate"
CI_COMPLETE_JOB = "CI Complete"
CI_DEPENDENCY_STEP = "Install locked gate and screenshot dependencies"
CI_RUN_KEYS = frozenset({"databaseId", "headSha", "attempt", "createdAt", "startedAt", "updatedAt",
                         "conclusion", "status", "event", "workflowName", "jobs"})
CI_FAILURE_CONCLUSIONS = frozenset({"failure", "timed_out", "startup_failure", "action_required"})
CI_TIMESTAMP_RE = re.compile(
    r"[0-9]{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-](?:(?:0\d|1[0-3]):[0-5]\d|14:00))", re.ASCII)
CI_SHA_RE = re.compile(r"[0-9a-f]{40}", re.ASCII)


def ci_timestamp(value, label):
    if not isinstance(value, str) or value.endswith("-00:00") or not CI_TIMESTAMP_RE.fullmatch(value):
        raise ValueError(f"{label}: missing or malformed timezone-aware timestamp")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def ci_span(start, end, label):
    start_at, end_at = ci_timestamp(start, f"{label}.startedAt"), ci_timestamp(end, f"{label}.completedAt")
    seconds = (end_at - start_at).total_seconds()
    if seconds < 0:
        raise ValueError(f"{label}: negative duration")
    return round(seconds, 3)


def ci_percentile(values, quantile):
    ordered = sorted(values)
    return round(ordered[math.ceil(quantile * len(ordered)) - 1], 3)


def ci_distribution(values):
    """Nearest-rank P50/P95. P95 stays unproven (null) below the 30-sample tail."""
    ordered = sorted(values)
    if not ordered:
        return {"n": 0, "p50": None, "p95": None, "min": None, "max": None}
    return {
        "n": len(ordered),
        "p50": round(statistics.median(ordered), 3),
        "p95": ci_percentile(ordered, .95) if len(ordered) >= CI_MIN_SAMPLES else None,
        "min": round(ordered[0], 3),
        "max": round(ordered[-1], 3),
    }


def ci_unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def ci_field(obj, *names):
    for name in names:
        if name in obj:
            return obj[name]
    return None


def ci_nonempty(value):
    return isinstance(value, str) and bool(value) and value.strip() == value and value.isprintable()


def ci_workflow_run(record, label):
    """Validate one `gh run list` record plus its `gh run view --json jobs` payload."""
    if not isinstance(record, dict):
        raise ValueError(f"{label}: run record must be an object")
    unknown = sorted(set(record) - CI_RUN_KEYS)
    if unknown:
        raise ValueError(f"{label}: unsupported keys {unknown}")
    run_id = ci_field(record, "databaseId", "database_id")
    if type(run_id) is not int or run_id <= 0:
        raise ValueError(f"{label}: databaseId must be a positive integer")
    head = ci_field(record, "headSha", "head_sha")
    if not isinstance(head, str) or not CI_SHA_RE.fullmatch(head):
        raise ValueError(f"{label}: headSha must be a 40-character lowercase hex digest")
    attempt = record.get("attempt", 1)
    if type(attempt) is not int or attempt < 1:
        raise ValueError(f"{label}: attempt must be a positive integer")
    workflow = record.get("workflowName")
    if workflow is not None and not ci_nonempty(workflow):
        raise ValueError(f"{label}: workflowName must be a nonempty string")
    event = record.get("event")
    if event is not None and not ci_nonempty(event):
        raise ValueError(f"{label}: event must be a nonempty string")
    created = ci_timestamp(record.get("createdAt"), f"{label}.createdAt")
    started_raw = record.get("startedAt")
    updated_raw = record.get("updatedAt")
    started = ci_timestamp(started_raw, f"{label}.startedAt") if started_raw is not None else None
    updated = ci_timestamp(updated_raw, f"{label}.updatedAt") if updated_raw is not None else None
    if started is not None and started < created:
        raise ValueError(f"{label}: startedAt precedes createdAt (out-of-order timestamps)")
    if updated is not None and started is not None and updated < started:
        raise ValueError(f"{label}: updatedAt precedes startedAt (out-of-order timestamps)")
    status = record.get("status")
    if status is not None and not ci_nonempty(status):
        raise ValueError(f"{label}: status must be a nonempty string")
    conclusion = record.get("conclusion")
    if conclusion is not None and not ci_nonempty(conclusion):
        raise ValueError(f"{label}: conclusion must be a nonempty string or null")
    jobs = record.get("jobs")
    if jobs is not None and not isinstance(jobs, list):
        raise ValueError(f"{label}: jobs must be a list")
    return {
        "run": run_id, "head": head, "attempt": attempt, "workflow": workflow, "event": event,
        "createdAt": created, "startedAt": started, "updatedAt": updated, "status": status,
        "conclusion": conclusion, "jobs": jobs,
    }


def ci_step_matches(step):
    """Recognize the locked dependency install step (and optional cache markers) by name."""
    if not isinstance(step, dict):
        return False
    name = ci_field(step, "name")
    if not isinstance(name, str):
        return False
    lowered = name.casefold()
    if CI_DEPENDENCY_STEP.casefold() in lowered:
        return True
    return "install locked" in lowered or ("dependency" in lowered and "install" in lowered) or (
        "dependencies" in lowered and "install" in lowered)


def ci_step_cache(step, job):
    """Extract cache status from explicit step/job annotations; never infer a hit."""
    for container in (step, job):
        if not isinstance(container, dict):
            continue
        for key in ("cacheHit", "cache_hit", "cache"):
            if key not in container:
                continue
            value = container[key]
            if value is True or value is False:
                return "hit" if value else "miss"
            if isinstance(value, str):
                lowered = value.casefold()
                if lowered in ("hit", "cached", "cache-hit", "true"):
                    return "hit"
                if lowered in ("miss", "uncached", "cache-miss", "false"):
                    return "miss"
                if lowered == "unknown":
                    return "unknown"
    annotations = []
    for container in (step, job):
        if isinstance(container, dict) and isinstance(container.get("annotations"), list):
            annotations.extend(container["annotations"])
    for annotation in annotations:
        if isinstance(annotation, str):
            lowered = annotation.casefold()
            if "cache hit" in lowered or "cache-hit" in lowered or "cache restored" in lowered:
                return "hit"
            if "cache miss" in lowered or "cache-miss" in lowered:
                return "miss"
    return "unknown"


def ci_step_duration(step, label):
    completed = ci_field(step, "completedAt", "completed_at")
    started = ci_field(step, "startedAt", "started_at")
    if completed is None or started is None:
        return None
    return ci_span(started, completed, label)


def ci_job_facts(run, label):
    """Return per-job timings, dependency-install durations, and explicit cache status."""
    jobs = run["jobs"]
    if jobs is None:
        return {"gate_seconds": None, "complete_seconds": None, "install_seconds": None,
                "cache": "unknown", "missing": "jobs"}
    by_name = {}
    for index, job in enumerate(jobs, 1):
        if not isinstance(job, dict):
            raise ValueError(f"{label}.jobs[{index}]: job must be an object")
        name = ci_field(job, "name")
        if not ci_nonempty(name):
            raise ValueError(f"{label}.jobs[{index}]: missing job name")
        if name in by_name:
            raise ValueError(f"{label}: duplicate job {name!r}")
        by_name[name] = job
    facts = {"gate_seconds": None, "complete_seconds": None, "install_seconds": None,
             "cache": "unknown", "missing": None}
    gate = by_name.get(CI_GATE_JOB)
    complete = by_name.get(CI_COMPLETE_JOB)
    if gate is None:
        facts["missing"] = "gate"
    if complete is None:
        facts["missing"] = "CI Complete" if facts["missing"] is None else facts["missing"]
    if gate is not None:
        completed = ci_field(gate, "completedAt", "completed_at")
        started = ci_field(gate, "startedAt", "started_at")
        if completed is not None and started is not None:
            facts["gate_seconds"] = ci_span(started, completed, f"{label}.gate")
        steps = ci_field(gate, "steps")
        if isinstance(steps, list):
            install_steps = [step for step in steps if ci_step_matches(step)]
            if len(install_steps) > 1:
                raise ValueError(f"{label}: multiple dependency install steps in gate")
            for step in steps:
                cache = ci_step_cache(step, gate)
                if cache != "unknown":
                    facts["cache"] = cache
                if install_steps and step is install_steps[0]:
                    facts["install_seconds"] = ci_step_duration(step, f"{label}.install")
        elif steps is not None:
            raise ValueError(f"{label}: gate steps must be a list")
        if facts["cache"] == "unknown":
            facts["cache"] = ci_step_cache({}, gate)
    if complete is not None:
        completed = ci_field(complete, "completedAt", "completed_at")
        started = ci_field(complete, "startedAt", "started_at")
        if completed is not None and started is not None:
            facts["complete_seconds"] = ci_span(started, completed, f"{label}.CI Complete")
    return facts


def ci_classify(run, facts, seen_heads):
    """Assign one mutually exclusive category; never drop a malformed record silently."""
    if run["status"] in ("queued", "in_progress", "waiting", "requested", "pending") or run["conclusion"] is None:
        return "incomplete"
    if run["conclusion"] == "cancelled":
        return "cancelled"
    if run["conclusion"] in CI_FAILURE_CONCLUSIONS:
        return "failure"
    if run["conclusion"] != "success":
        return "other_conclusion"
    if run["attempt"] > 1 or seen_heads.get(run["head"], 0) > 1:
        return "rerun"
    if facts["missing"] is not None:
        return "incomplete"
    if facts["gate_seconds"] is None or facts["complete_seconds"] is None:
        return "missing_timestamps"
    return "valid"


def ci_sample(record, index, seen_heads):
    label = f"sample[{index}]"
    run = ci_workflow_run(record, label)
    facts = ci_job_facts(run, label)
    queued = None
    if run["startedAt"] is not None:
        queued = round((run["startedAt"] - run["createdAt"]).total_seconds(), 3)
    run_seconds = None
    if run["startedAt"] is not None and run["updatedAt"] is not None:
        run_seconds = round((run["updatedAt"] - run["createdAt"]).total_seconds(), 3)
    category = ci_classify(run, facts, seen_heads)
    if category == "valid" and run_seconds is None:
        category = "missing_timestamps"
    if category == "valid" and facts["install_seconds"] is None:
        category = "missing_install_step"
    return {
        "run": run["run"], "head": run["head"], "attempt": run["attempt"],
        "conclusion": run["conclusion"], "status": run["status"],
        "category": category, "queued_seconds": queued, "run_seconds": run_seconds,
        "gate_seconds": facts["gate_seconds"], "complete_seconds": facts["complete_seconds"],
        "install_seconds": facts["install_seconds"], "cache": facts["cache"],
    }


def ci_analyze(records):
    """Compute same-definition CI timing distributions and explicit categories."""
    if not isinstance(records, list):
        raise ValueError("sample file must contain a JSON array of run objects")
    seen_heads = {}
    for record in records:
        if isinstance(record, dict) and isinstance(ci_field(record, "headSha", "head_sha"), str):
            head = ci_field(record, "headSha", "head_sha")
            seen_heads[head] = seen_heads.get(head, 0) + 1
    samples, errors, seen_runs = [], [], set()
    for index, record in enumerate(records, 1):
        try:
            sample = ci_sample(record, index, seen_heads)
            key = (sample["run"], sample["attempt"])
            if key in seen_runs:
                raise ValueError(f"duplicate run {sample['run']} attempt {sample['attempt']}")
            seen_runs.add(key)
            samples.append(sample)
        except ValueError as error:
            errors.append({"index": index, "error": str(error)})
    categories = {}
    for sample in samples:
        categories[sample["category"]] = categories.get(sample["category"], 0) + 1
    valid = [sample for sample in samples if sample["category"] == "valid"]
    queued = [s["queued_seconds"] for s in samples if s["queued_seconds"] is not None]
    cancelled = [s for s in samples if s["category"] == "cancelled"]
    failed = [s for s in samples if s["category"] == "failure"]
    reruns = [s for s in samples if s["attempt"] > 1 or seen_heads.get(s["head"], 0) > 1]
    cache_counts = {"hit": 0, "miss": 0, "unknown": 0}
    for sample in valid:
        cache_counts[sample["cache"]] += 1
    total = len(records)
    valid_n = len(valid)
    report = {
        "contract": CI_CONTRACT,
        "total": total,
        "accepted": len(samples),
        "rejected": len(errors),
        "errors": errors,
        "categories": categories,
        "queued_seconds": ci_distribution(queued),
        "cancelled": {"n": len(cancelled), "rate": round(len(cancelled) / total, 4) if total else None,
                      "run_ids": [s["run"] for s in cancelled]},
        "failure": {"n": len(failed), "rate": round(len(failed) / total, 4) if total else None,
                    "run_ids": [s["run"] for s in failed]},
        "rerun": {"n": len(reruns), "rate": round(len(reruns) / total, 4) if total else None,
                  "run_ids": [s["run"] for s in reruns]},
        "cache": {"counts": cache_counts, "hit_rate": (
            round(cache_counts["hit"] / valid_n, 4) if valid_n else None)},
        "run_to_complete_seconds": ci_distribution([s["run_seconds"] for s in valid]),
        "dependency_install_seconds": ci_distribution([s["install_seconds"] for s in valid]),
        "proven": valid_n >= CI_MIN_SAMPLES,
        "status": "proven" if valid_n >= CI_MIN_SAMPLES else "unproven",
        "min_samples": CI_MIN_SAMPLES,
        "samples": samples,
    }
    if valid_n < CI_MIN_SAMPLES:
        report["reason"] = f"only {valid_n} valid samples; at least {CI_MIN_SAMPLES} required"
    return report


def ci_reduction(before, after):
    if before is None or after is None or before == 0:
        return None
    return round((before - after) / before, 4)


def ci_compare(before_records, after_records):
    """Recompute baseline vs candidate with explicit unproven semantics below 30 samples."""
    before = ci_analyze(before_records)
    after = ci_analyze(after_records)
    run_before = before["run_to_complete_seconds"]["p95"]
    run_after = after["run_to_complete_seconds"]["p95"]
    install_before = before["dependency_install_seconds"]["p50"]
    install_after = after["dependency_install_seconds"]["p50"]
    run_drop = ci_reduction(run_before, run_after)
    install_drop = ci_reduction(install_before, install_after)
    sufficient = before["proven"] and after["proven"]
    proven = sufficient and run_drop is not None and install_drop is not None
    targets = {
        "run_to_complete_p95": {"reduction": run_drop, "target": CI_TARGETS["run_to_complete_p95_reduction"],
                                "met": None if not proven else run_drop >= CI_TARGETS["run_to_complete_p95_reduction"]},
        "dependency_install_p50": {"reduction": install_drop,
                                   "target": CI_TARGETS["dependency_install_p50_reduction"],
                                   "met": None if not proven else install_drop >= CI_TARGETS["dependency_install_p50_reduction"]},
    }
    if not sufficient:
        status = "unproven"
        reason = (f"before n={before['run_to_complete_seconds']['n']}, "
                  f"after n={after['run_to_complete_seconds']['n']}; both need >= {CI_MIN_SAMPLES} valid samples")
    elif not proven:
        status = "unproven"
        reason = "a required distribution has no defined percentile"
    else:
        status = "proven"
        reason = None
    result = {
        "contract": CI_CONTRACT,
        "status": status,
        "proven": proven,
        "min_samples": CI_MIN_SAMPLES,
        "targets": targets,
        "before": before,
        "after": after,
    }
    if reason:
        result["reason"] = reason
    return result


def ci_cli(args):
    def load(path):
        raw = path.read_text(encoding="utf-8")
        return json.loads(raw, object_pairs_hook=ci_unique_keys)

    try:
        if args.ci_sample:
            report = ci_analyze(load(args.ci_sample))
        elif args.ci_compare:
            report = ci_compare(load(args.ci_compare[0]), load(args.ci_compare[1]))
        else:
            raise ValueError("choose --ci-sample or --ci-compare BEFORE AFTER")
    except (OSError, ValueError, TypeError, RecursionError) as error:
        print(f"benchmark.py: {error}", file=sys.stderr)
        raise SystemExit(2)
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, help="trusted complete snapshot of the old version")
    parser.add_argument("--candidate", type=Path, default=ROOT)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--workload", choices=["sessions", "ui", "calibration"], default="sessions")
    parser.add_argument("--sessions", type=int, default=8)
    parser.add_argument("--progress", action="store_true", help="emit validated pairs to stderr as JSON Lines")
    parser.add_argument("--ci-sample", type=Path, metavar="FILE",
                        help="offline CI timing contract over one gh run list/view JSON export")
    parser.add_argument("--ci-compare", type=Path, nargs=2, metavar=("BEFORE", "AFTER"),
                        help="offline baseline vs candidate CI contract comparison")
    opts = parser.parse_args()
    if opts.ci_sample or opts.ci_compare:
        ci_cli(opts)
        return
    if opts.baseline is None:
        parser.error("--baseline is required unless --ci-sample or --ci-compare is used")
    roots = [opts.baseline.resolve(), opts.candidate.resolve()]
    if opts.runs < 1 or opts.sessions < 0 or roots[0] == roots[1]:
        parser.error("use two distinct trees, positive runs and nonnegative session count")
    results = [[], []]
    if opts.workload == "sessions":
        from gate import resolve_bash_runner

        bash, style = resolve_bash_runner()
        if not bash or style == "wsl":
            parser.error("requires native Bash or Git Bash")
    for i in range(opts.runs):
        with tempfile.TemporaryDirectory(prefix="skills-pair-") as temp:
            sandbox = Path(temp).resolve()
            if opts.workload == "ui":
                make_pair(sandbox)
            elif opts.workload == "calibration":
                make_calibration(sandbox)
            now = int(time.time())
            proofs = []
            for arm in (i % 2, 1 - i % 2):
                if opts.workload == "sessions":
                    data, proof = sessions(roots[arm], sandbox, bash, opts.sessions, now)
                else:
                    command = screenshot if opts.workload == "ui" else calibrate
                    data, proof = command(roots[arm], sandbox, arm == 1)
                results[arm].append(data)
                proofs.append(proof)
            if proofs[0] != proofs[1]:
                raise RuntimeError(f"run {i + 1}: observable results differ")
            if opts.progress:
                print(json.dumps(dict(run=i + 1, baseline=results[0][-1], candidate=results[1][-1])),
                      file=sys.stderr, flush=True)
    old, new = map(aggregate, results)
    print(json.dumps(dict(workload=opts.workload, runs=opts.runs, sessions=opts.sessions if opts.workload == "sessions" else None,
                          baseline=old, candidate=new, ratio={k: round(old[k]["median"] / new[k]["median"], 3) for k in old},
                          samples=results), indent=2))


if __name__ == "__main__":
    main()
