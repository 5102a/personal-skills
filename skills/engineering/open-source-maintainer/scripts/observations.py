"""Validate a small, sanitized snapshot. No provider code or project modules are loaded."""

from collections import Counter
from datetime import datetime, timezone
import json
import re


POLICY = {
    "writers": int, "approvals": int, "self_approval": bool, "owner_review": bool,
    "required_checks": int, "strict": bool, "private_reporting": bool,
}
IDENTITY = {"project", "branch", "revision"}
JOB_FIELDS = {"id", "event", "revision", "outcome", "seconds"}
STEP_FIELDS = {"quality_s", "install_s"}
MAX_BYTES = 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_fields(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate JSON key")
    return result


def revision(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", value)


def count(value):
    # bool is an int subclass. True must never satisfy a count such as one approval.
    return type(value) is int and 0 <= value <= 2**31 - 1


def summarize_jobs(jobs):
    require(isinstance(jobs, list) and len(jobs) <= 2000, "invalid jobs sample")
    seen = set()
    events = Counter()
    outcomes = Counter()
    for job in jobs:
        require(isinstance(job, dict) and JOB_FIELDS <= job.keys() <= JOB_FIELDS | STEP_FIELDS,
                "unexpected or missing job field")
        key = job["id"]
        require(isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,128}", key)
                and key not in seen, "invalid or repeated job id")
        seen.add(key)
        require(revision(job["revision"]), "expected full job revision")
        require(job["event"] in ("pr", "main", "other"), "invalid job event")
        require(job["outcome"] in ("success", "failure", "cancelled", "other"), "invalid outcome")
        parts = [job[name] for name in STEP_FIELDS if name in job]
        require(count(job["seconds"]) and all(map(count, parts)) and sum(parts) <= job["seconds"],
                "invalid job duration or overlapping step totals")
        events[job["event"]] += 1
        outcomes[job["outcome"]] += 1

    # Missing timings are unknown, not zero. Total worker time is not elapsed wall time.
    def total(field):
        if jobs and all(field in job for job in jobs):
            return sum(job[field] for job in jobs)
        return None

    return {"sample_size": len(jobs), "events": dict(events), "outcomes": dict(outcomes),
            "job_seconds": total("seconds"), "quality_s": total("quality_s"),
            "install_s": total("install_s")}


def parse_snapshot(raw, expected):
    """Require an explicit target independent of the snapshot. This does not prove freshness."""
    require(len(raw) <= MAX_BYTES, "snapshot exceeds 1 MiB")
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields)
    except (json.JSONDecodeError, UnicodeError, RecursionError) as exc:
        raise ValueError("invalid snapshot JSON") from exc
    required = IDENTITY | {"schema", "observed_at"}
    require(isinstance(data, dict) and required <= data.keys() <= required | {"policy", "jobs"},
            "unexpected or missing snapshot field")
    require(type(data["schema"]) is int and data["schema"] == 1, "unknown snapshot schema")
    require(revision(data["revision"]) and all(
        isinstance(data[k], str) and 0 < len(data[k]) <= 256 and data[k].isprintable()
        and data[k].strip() == data[k] and data[k] == expected.get(k) for k in IDENTITY
    ), "snapshot does not match the expected project, branch and revision")
    stamp = data["observed_at"]
    require(isinstance(stamp, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", stamp),
            "expected UTC timestamp YYYY-MM-DDTHH:MM:SSZ")
    try:
        captured = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("invalid observation date") from exc
    require(captured <= datetime.now(timezone.utc), "observation is in the future")

    policy = data.get("policy", {})
    require(isinstance(policy, dict) and policy.keys() <= POLICY.keys(), "unknown policy field")
    for key, value in policy.items():
        valid = count(value) if POLICY[key] is int else type(value) is bool
        require(valid, "invalid policy field type or range")
    return {"revision": data["revision"], "observed_at": stamp,
            "policy": {name: policy.get(name) for name in POLICY},
            "ci": summarize_jobs(data["jobs"]) if "jobs" in data else None}
