#!/usr/bin/env python3
"""Run paired CLI workloads against two local trees without touching client state."""

import argparse
from datetime import datetime, timezone
from fractions import Fraction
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
CI_WORKFLOW_NAME = "Skill Admission Gate"
CI_EVENT = "pull_request"
CI_GATE_JOB = "gate"
CI_COMPLETE_JOB = "CI Complete"
CI_DEPENDENCY_STEP = "Install locked gate and screenshot dependencies"
CI_STEP_CONTROL_CHARS = "\x1c\x1d\x1e\x1f"
CI_RUN_KEYS = frozenset({"databaseId", "headSha", "attempt", "createdAt", "startedAt", "updatedAt",
                         "conclusion", "status", "event", "workflowName", "jobs"})
CI_FAILURE_CONCLUSIONS = frozenset({"failure", "timed_out", "startup_failure", "action_required"})
CI_TIMESTAMP_RE = re.compile(
    r"[0-9]{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-](?:(?:0\d|1[0-3]):[0-5]\d|14:00))", re.ASCII)
CI_SHA_RE = re.compile(r"[0-9a-f]{40}", re.ASCII)
CI_CACHE_VALUES = frozenset({"hit", "miss", "unknown"})
US = 1_000_000


def ci_epoch_us(value, label):
    """Parse a timezone-aware timestamp into exact UTC microseconds."""
    if not isinstance(value, str) or value.endswith("-00:00") or not CI_TIMESTAMP_RE.fullmatch(value):
        raise ValueError(f"{label}: missing or malformed timezone-aware timestamp")
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
        delta = moment - datetime(1970, 1, 1, tzinfo=timezone.utc)
    except (ValueError, OverflowError) as error:
        raise ValueError(f"{label}: timestamp out of supported UTC range") from error
    return (delta.days * 86400 + delta.seconds) * US + delta.microseconds


def ci_seconds(us):
    return None if us is None else round(float(Fraction(us) / US), 6)


def ci_unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def ci_reject_constant(token):
    raise ValueError(f"non-standard JSON constant {token!r}")


def ci_check_finite(value, label):
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{label}: non-finite number")
    if isinstance(value, dict):
        for key, item in value.items():
            ci_check_finite(item, label)
    elif isinstance(value, list):
        for item in value:
            ci_check_finite(item, label)
    return value


def ci_load(path):
    raw = path.read_text(encoding="utf-8")
    return ci_check_finite(json.loads(raw, object_pairs_hook=ci_unique_keys,
                                      parse_constant=ci_reject_constant), str(path))


def ci_field(obj, *names):
    for name in names:
        if name in obj:
            return obj[name]
    return None


def ci_nonempty(value):
    return isinstance(value, str) and bool(value) and value.strip() == value and value.isprintable()


def ci_normalize_step_name(name, label="step"):
    """Normalize whitespace, rejecting Cc separators that str.split() would fold into spaces."""
    if any(char in CI_STEP_CONTROL_CHARS for char in name):
        raise ValueError(f"{label}: step name contains unsupported control characters")
    return " ".join(name.split())


def ci_timestamp_field(container, label, key, alt=None):
    """Parse one timestamp key; an alias pair must both be non-null valid and equal."""
    names = [key] + ([alt] if alt else [])
    present = [(name, container[name]) for name in names if name in container]
    if not present:
        return None
    if len(present) > 1:
        if any(value is None for _, value in present):
            raise ValueError(f"{label}: {key} and {alt} must both be non-null timestamps")
        parsed = [ci_epoch_us(value, f"{label}.{name}") for name, value in present]
        if parsed[0] != parsed[1]:
            raise ValueError(f"{label}: {key} and {alt} disagree")
        return parsed[0]
    name, value = present[0]
    return None if value is None else ci_epoch_us(value, f"{label}.{name}")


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
    if "attempt" not in record:
        raise ValueError(f"{label}: attempt is required")
    attempt = record["attempt"]
    if type(attempt) is not int or attempt < 1:
        raise ValueError(f"{label}: attempt must be a positive integer")
    workflow = record.get("workflowName")
    if workflow is not None and not ci_nonempty(workflow):
        raise ValueError(f"{label}: workflowName must be a nonempty string")
    event = record.get("event")
    if event is not None and not ci_nonempty(event):
        raise ValueError(f"{label}: event must be a nonempty string")
    created = ci_timestamp_field(record, label, "createdAt")
    if created is None:
        raise ValueError(f"{label}: createdAt is required")
    started = ci_timestamp_field(record, label, "startedAt")
    updated = ci_timestamp_field(record, label, "updatedAt")
    if started is not None and started < created:
        raise ValueError(f"{label}: startedAt precedes createdAt")
    if updated is not None and started is not None and updated < started:
        raise ValueError(f"{label}: updatedAt precedes startedAt")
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


def ci_cache_state(container, label):
    """Read only structured cache annotations; reject illegal types, never parse prose."""
    states = []
    for key in ("cacheHit", "cache_hit"):
        if key in container:
            value = container[key]
            if type(value) is not bool:
                raise ValueError(f"{label}.{key}: must be a JSON boolean")
            states.append("hit" if value else "miss")
    if "cache" in container:
        value = container["cache"]
        if not isinstance(value, str) or value not in CI_CACHE_VALUES:
            raise ValueError(f"{label}.cache: must be one of hit/miss/unknown")
        states.append(value)
    return states


def ci_step_matches(step):
    """Exact dependency-install step match after whitespace and case normalization."""
    name = ci_field(step, "name")
    if not isinstance(name, str):
        return False
    return ci_normalize_step_name(name).casefold() == CI_DEPENDENCY_STEP.casefold()


def ci_step_duration(step, label):
    started = ci_timestamp_field(step, label, "startedAt", "started_at")
    completed = ci_timestamp_field(step, label, "completedAt", "completed_at")
    if started is not None and completed is not None and completed < started:
        raise ValueError(f"{label}: step completedAt precedes startedAt")
    return started, completed


def ci_identity_check(job, run, label):
    for key in ("runId", "run_id", "databaseId"):
        if key in job and (type(job[key]) is not int or job[key] != run["run"]):
            raise ValueError(f"{label}.{key}: does not match run databaseId")
    for key in ("attempt", "runAttempt", "run_attempt"):
        if key in job and (type(job[key]) is not int or job[key] != run["attempt"]):
            raise ValueError(f"{label}.{key}: does not match run attempt")
    for key in ("headSha", "head_sha"):
        if key in job and job[key] != run["head"]:
            raise ValueError(f"{label}.{key}: does not match run headSha")


def ci_optional_text(container, label, key):
    value = container.get(key)
    if value is not None and not ci_nonempty(value):
        raise ValueError(f"{label}.{key}: must be a nonempty string or null")
    return value


def ci_validate_step(step, label):
    """Validate one step object's name, status, timestamps and cache fields."""
    if not isinstance(step, dict):
        raise ValueError(f"{label}: step must be an object")
    name = step.get("name")
    if not isinstance(name, str):
        raise ValueError(f"{label}: step name must be a string")
    normalized = ci_normalize_step_name(name, label)
    if not normalized or not normalized.isprintable():
        raise ValueError(f"{label}: step name must contain printable text")
    ci_optional_text(step, label, "status")
    ci_optional_text(step, label, "conclusion")
    ci_step_duration(step, label)
    return ci_cache_state(step, label)


def ci_validate_job(job, run, label):
    """Validate one job object's identity, status, timestamps, cache and steps."""
    if not isinstance(job, dict):
        raise ValueError(f"{label}: job must be an object")
    name = ci_field(job, "name")
    if not ci_nonempty(name):
        raise ValueError(f"{label}: missing job name")
    ci_identity_check(job, run, label)
    ci_optional_text(job, label, "status")
    ci_optional_text(job, label, "conclusion")
    started = ci_timestamp_field(job, label, "startedAt", "started_at")
    completed = ci_timestamp_field(job, label, "completedAt", "completed_at")
    if started is not None and completed is not None and completed < started:
        raise ValueError(f"{label}: completedAt precedes startedAt")
    cache = ci_cache_state(job, label)
    steps = None
    if "steps" in job:
        steps = job["steps"]
        if not isinstance(steps, list):
            raise ValueError(f"{label}.steps: must be a list")
        for index, step in enumerate(steps, 1):
            ci_validate_step(step, f"{label}.steps[{index}]")
    return name, {"started": started, "completed": completed,
                  "status": job.get("status"), "conclusion": job.get("conclusion"),
                  "cache": cache, "steps": steps}


def ci_job_facts(run, label):
    """Validate every present job and step before applying business classification."""
    jobs = run["jobs"]
    facts = {"present": jobs is not None, "gate": None, "complete": None,
             "gate_started": None, "gate_completed": None, "gate_status": None, "gate_conclusion": None,
             "complete_started": None, "complete_completed": None, "complete_status": None,
             "complete_conclusion": None, "install_started": None, "install_completed": None,
             "install_status": None, "install_conclusion": None, "cache": "unknown",
             "install_found": False}
    if jobs is None:
        return facts
    by_name = {}
    for index, job in enumerate(jobs, 1):
        job_label = f"{label}.jobs[{index}]"
        name, details = ci_validate_job(job, run, job_label)
        if name in by_name:
            raise ValueError(f"{label}: duplicate job {name!r}")
        by_name[name] = (details, job_label)
    for key, tag in ((CI_GATE_JOB, "gate"), (CI_COMPLETE_JOB, "complete")):
        if key not in by_name:
            continue
        details, _ = by_name[key]
        facts[f"{tag}_started"] = details["started"]
        facts[f"{tag}_completed"] = details["completed"]
        facts[f"{tag}_status"] = details["status"]
        facts[f"{tag}_conclusion"] = details["conclusion"]
        if key == CI_GATE_JOB:
            facts["gate"] = details
        else:
            facts["complete"] = details
    if CI_GATE_JOB not in by_name:
        return facts
    gate_details, gate_label = by_name[CI_GATE_JOB]
    install_steps = []
    for index, step in enumerate(gate_details["steps"] or [], 1):
        if ci_step_matches(step):
            install_steps.append((index, step))
    if len(install_steps) > 1:
        raise ValueError(f"{label}: multiple dependency install steps in gate")
    if install_steps:
        index, step = install_steps[0]
        step_label = f"{gate_label}.steps[{index}]"
        facts["install_found"] = True
        facts["install_started"] = ci_timestamp_field(step, step_label, "startedAt", "started_at")
        facts["install_completed"] = ci_timestamp_field(step, step_label, "completedAt", "completed_at")
        facts["install_status"] = step.get("status")
        facts["install_conclusion"] = step.get("conclusion")
        states = set(ci_cache_state(step, step_label)) | set(gate_details["cache"])
        if len(states) == 1:
            facts["cache"] = states.pop()
    return facts


def ci_scope_ok(run):
    """Same-definition scope: workflow and event must be explicit and exactly match."""
    return run["workflow"] == CI_WORKFLOW_NAME and run["event"] == CI_EVENT


def ci_classify(run, facts, seen_heads):
    """One mutually exclusive category per record; every accepted record is counted."""
    if not ci_scope_ok(run):
        return "out_of_scope"
    if run["status"] != "completed" or run["conclusion"] is None:
        return "incomplete"
    if run["conclusion"] == "cancelled":
        return "cancelled"
    if run["conclusion"] in CI_FAILURE_CONCLUSIONS:
        return "failure"
    if run["conclusion"] != "success":
        return "other_conclusion"
    if run["attempt"] > 1 or seen_heads.get(run["head"], 0) > 1:
        return "rerun"
    if not facts["present"] or facts["gate"] is None or facts["complete"] is None:
        return "incomplete"
    if facts["gate_status"] != "completed" or facts["gate_conclusion"] != "success":
        return "incomplete"
    if facts["complete_status"] != "completed" or facts["complete_conclusion"] != "success":
        return "incomplete"
    if (facts["gate_started"] is None or facts["gate_completed"] is None
            or facts["complete_started"] is None or facts["complete_completed"] is None
            or run["startedAt"] is None or run["updatedAt"] is None):
        return "missing_timestamps"
    if not facts["install_found"]:
        return "missing_install_step"
    if (facts["install_started"] is None or facts["install_completed"] is None
            or facts["install_status"] != "completed" or facts["install_conclusion"] != "success"):
        return "invalid_install_step"
    if not (run["createdAt"] <= run["startedAt"] <= facts["gate_started"]
            <= facts["install_started"] <= facts["install_completed"]
            <= facts["gate_completed"] <= facts["complete_started"]
            <= facts["complete_completed"]):
        return "out_of_order_timestamps"
    if run["updatedAt"] < facts["complete_completed"]:
        return "out_of_order_timestamps"
    return "valid"


def ci_sample(record, index, seen_heads):
    label = f"sample[{index}]"
    run = ci_workflow_run(record, label)
    facts = ci_job_facts(run, label)
    queued = None if run["startedAt"] is None else run["startedAt"] - run["createdAt"]
    execution = None
    if run["startedAt"] is not None and facts["complete_completed"] is not None:
        execution = facts["complete_completed"] - run["startedAt"]
    if execution is not None and execution < 0:
        raise ValueError(f"{label}: CI Complete precedes run start")
    install = None
    if facts["install_started"] is not None and facts["install_completed"] is not None:
        install = facts["install_completed"] - facts["install_started"]
    category = ci_classify(run, facts, seen_heads)
    return {
        "run": run["run"], "head": run["head"], "attempt": run["attempt"],
        "workflow": run["workflow"], "event": run["event"],
        "conclusion": run["conclusion"], "status": run["status"],
        "category": category, "cache": facts["cache"],
        "_queued_us": queued, "_execution_us": execution, "_install_us": install,
        "_gate_us": (facts["gate_completed"] - facts["gate_started"]
                     if facts["gate_started"] is not None and facts["gate_completed"] is not None else None),
        "_complete_us": (facts["complete_completed"] - facts["complete_started"]
                         if facts["complete_started"] is not None and facts["complete_completed"] is not None else None),
        "_canonical": json.dumps(record, sort_keys=True, separators=(",", ":")),
    }


def ci_distribution(values):
    """Exact integer order statistics: P50 is the median (mean of two middles when even);
    P95 uses nearest rank and stays null below 30 samples."""
    ordered = sorted(values)
    if not ordered:
        return {"n": 0, "p50": None, "p95": None, "min": None, "max": None}
    mid = len(ordered) // 2
    median = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2
    return {
        "n": len(ordered),
        "p50": round(median / US, 6),
        "p95": round(ordered[math.ceil(.95 * len(ordered)) - 1] / US, 6) if len(ordered) >= CI_MIN_SAMPLES else None,
        "min": round(ordered[0] / US, 6),
        "max": round(ordered[-1] / US, 6),
    }


def ci_validate_all(records, source):
    """Fail-closed structural validation, then order-independent canonical dedupe."""
    if not isinstance(records, list):
        raise ValueError(f"{source}: sample file must contain a JSON array of run objects")
    parsed = []
    for index, record in enumerate(records, 1):
        label = f"{source}[{index}]"
        run = ci_workflow_run(record, label)
        parsed.append((run["run"], run["attempt"], index, record))
    parsed.sort(key=lambda item: (item[0], item[1], item[2]))
    deduped, seen = [], {}
    for run_id, attempt, index, record in parsed:
        key = (run_id, attempt)
        canonical = json.dumps(record, sort_keys=True, separators=(",", ":"))
        if key in seen:
            if seen[key] != canonical:
                raise ValueError(f"{source}: conflicting duplicate run {run_id} attempt {attempt}")
            continue
        seen[key] = canonical
        deduped.append((run_id, attempt, record))
    return deduped


def ci_prepare(records, source="samples"):
    deduped = ci_validate_all(records, source)
    seen_heads = {}
    for _, _, record in deduped:
        head = ci_field(record, "headSha", "head_sha")
        seen_heads[head] = seen_heads.get(head, 0) + 1
    samples = [ci_sample(record, index, seen_heads) for index, (_, _, record) in enumerate(deduped, 1)]
    return samples, deduped


def ci_public(sample):
    return {key: value for key, value in sample.items() if not key.startswith("_")}


def ci_report(samples, deduped):
    categories = {}
    for sample in samples:
        categories[sample["category"]] = categories.get(sample["category"], 0) + 1
    valid = [sample for sample in samples if sample["category"] == "valid"]
    queued = [s["_queued_us"] for s in samples if s["_queued_us"] is not None]
    cancelled = [s for s in samples if s["category"] == "cancelled"]
    failed = [s for s in samples if s["category"] == "failure"]
    reruns = [s for s in samples if s["category"] == "rerun"]
    head_counts = {}
    for _, _, record in deduped:
        head = ci_field(record, "headSha", "head_sha")
        head_counts[head] = head_counts.get(head, 0) + 1
    repeated_heads = sorted(head for head, count in head_counts.items() if count > 1)
    cache_counts = {"hit": 0, "miss": 0, "unknown": 0}
    for sample in valid:
        cache_counts[sample["cache"]] += 1
    known_cache = cache_counts["hit"] + cache_counts["miss"]
    total = len(samples)
    if sum(categories.values()) != total:
        raise ValueError("category counts do not sum to total")
    valid_n = len(valid)
    report = {
        "contract": CI_CONTRACT,
        "total": total,
        "categories": categories,
        "category_sum": sum(categories.values()),
        "queued_seconds": ci_distribution(queued),
        "cancelled": {"n": len(cancelled), "rate": round(len(cancelled) / total, 4) if total else None,
                      "run_ids": [s["run"] for s in cancelled]},
        "failure": {"n": len(failed), "rate": round(len(failed) / total, 4) if total else None,
                    "run_ids": [s["run"] for s in failed]},
        "rerun": {"n": len(reruns), "rate": round(len(reruns) / total, 4) if total else None,
                  "run_ids": [s["run"] for s in reruns], "repeated_head_shas": repeated_heads},
        "cache": {"counts": cache_counts, "hit_rate": (
            round(cache_counts["hit"] / known_cache, 4) if known_cache else None)},
        "run_to_complete_seconds": ci_distribution([s["_execution_us"] for s in valid]),
        "dependency_install_seconds": ci_distribution([s["_install_us"] for s in valid]),
        "proven": valid_n >= CI_MIN_SAMPLES,
        "status": "proven" if valid_n >= CI_MIN_SAMPLES else "unproven",
        "min_samples": CI_MIN_SAMPLES,
        "samples": [ci_public(sample) for sample in samples],
    }
    if valid_n < CI_MIN_SAMPLES:
        report["reason"] = f"only {valid_n} valid samples; at least {CI_MIN_SAMPLES} required"
    return report


def ci_analyze(records):
    """Compute same-definition CI timing distributions and explicit categories."""
    samples, deduped = ci_prepare(records)
    return ci_report(samples, deduped)


def ci_p95_us(values):
    ordered = sorted(values)
    return ordered[math.ceil(.95 * len(ordered)) - 1]


def ci_p50_us(values):
    """Exact median in microseconds, expressed as a Fraction to keep even counts exact."""
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return Fraction(ordered[mid])
    return Fraction(ordered[mid - 1] + ordered[mid], 2)


def ci_compare(before_records, after_records):
    """Recompute baseline vs candidate; targets are judged on exact integers."""
    before_samples, before_rows = ci_prepare(before_records, "before")
    after_samples, after_rows = ci_prepare(after_records, "after")
    before_ids = {(run_id, attempt) for run_id, attempt, _ in before_rows}
    after_ids = {(run_id, attempt) for run_id, attempt, _ in after_rows}
    overlap = sorted(before_ids & after_ids)
    if overlap:
        raise ValueError(f"before and after share run attempts: {overlap}")
    before = ci_report(before_samples, before_rows)
    after = ci_report(after_samples, after_rows)
    before_valid = [s for s in before_samples if s["category"] == "valid"]
    after_valid = [s for s in after_samples if s["category"] == "valid"]
    sufficient = len(before_valid) >= CI_MIN_SAMPLES and len(after_valid) >= CI_MIN_SAMPLES
    run_before = ci_p95_us([s["_execution_us"] for s in before_valid]) if sufficient else None
    run_after = ci_p95_us([s["_execution_us"] for s in after_valid]) if sufficient else None
    install_before = ci_p50_us([s["_install_us"] for s in before_valid]) if sufficient else None
    install_after = ci_p50_us([s["_install_us"] for s in after_valid]) if sufficient else None
    if not sufficient:
        status, reason = "unproven", (
            f"before n={len(before_valid)}, after n={len(after_valid)}; both need >= {CI_MIN_SAMPLES} valid samples")
    elif run_before <= 0 or install_before <= 0:
        status, reason = "unproven", "baseline percentile is zero; relative reduction is undefined"
    else:
        status, reason = "proven", None
    proven = status == "proven"
    run_met = (Fraction(run_after) * 4 <= Fraction(run_before) * 3) if proven else None
    install_met = (install_after * 10 <= install_before * 7) if proven else None
    run_drop = (float(round(Fraction(run_before - run_after, run_before), 6))
                if proven else None)
    install_drop = (float(round(Fraction(install_before - install_after, install_before), 6))
                    if proven else None)
    targets = {
        "run_to_complete_p95": {"before_seconds": ci_seconds(run_before), "after_seconds": ci_seconds(run_after),
                                "reduction": run_drop, "target": CI_TARGETS["run_to_complete_p95_reduction"],
                                "met": run_met},
        "dependency_install_p50": {"before_seconds": ci_seconds(install_before),
                                   "after_seconds": ci_seconds(install_after),
                                   "reduction": install_drop,
                                   "target": CI_TARGETS["dependency_install_p50_reduction"],
                                   "met": install_met},
    }
    result = {
        "contract": CI_CONTRACT,
        "status": status,
        "proven": status == "proven",
        "min_samples": CI_MIN_SAMPLES,
        "targets": targets,
        "before": before,
        "after": after,
    }
    if reason:
        result["reason"] = reason
    return result


def ci_cli(args):
    try:
        if args.ci_sample is not None:
            report = ci_analyze(ci_load(args.ci_sample))
        elif args.ci_compare is not None:
            report = ci_compare(ci_load(args.ci_compare[0]), ci_load(args.ci_compare[1]))
        else:
            raise ValueError("choose --ci-sample or --ci-compare BEFORE AFTER")
    except (OSError, ValueError, TypeError, RecursionError, AssertionError) as error:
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
    ci_group = parser.add_mutually_exclusive_group()
    ci_group.add_argument("--ci-sample", type=Path, metavar="FILE",
                          help="offline CI timing contract over one gh run list/view JSON export")
    ci_group.add_argument("--ci-compare", type=Path, nargs=2, metavar=("BEFORE", "AFTER"),
                          help="offline baseline vs candidate CI contract comparison")
    opts = parser.parse_args()
    if opts.ci_sample is not None or opts.ci_compare is not None:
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
