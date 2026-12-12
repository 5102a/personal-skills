#!/usr/bin/env python3
"""Run paired CLI workloads against two local trees without touching client state."""

import argparse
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True, help="trusted complete snapshot of the old version")
    parser.add_argument("--candidate", type=Path, default=ROOT)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--workload", choices=["sessions", "ui", "calibration"], default="sessions")
    parser.add_argument("--sessions", type=int, default=8)
    parser.add_argument("--progress", action="store_true", help="emit validated pairs to stderr as JSON Lines")
    opts = parser.parse_args()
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
