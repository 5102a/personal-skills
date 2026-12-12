#!/usr/bin/env python3
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path


DEFAULT_LEASE_SECONDS = 6 * 60 * 60
STATE_VERSION = 2

INTENT_TYPES = {
    "behavior-change",
    "refactor",
    "test",
    "docs",
    "api-contract",
    "state-schema",
    "config",
    "build",
    "dependency",
    "security",
}

HIGH_RISK_INTENT_TYPES = {
    "api-contract",
    "state-schema",
    "config",
    "build",
    "dependency",
    "security",
}


def run_git(args, cwd):
    try:
        return subprocess.check_output(["git", "-C", str(cwd), *args], stderr=subprocess.DEVNULL, encoding="utf-8", errors="surrogateescape").strip()
    except subprocess.CalledProcessError:
        return ""


def run_git_preserve(args, cwd):
    try:
        return subprocess.check_output(["git", "-C", str(cwd), *args], stderr=subprocess.DEVNULL, encoding="utf-8", errors="surrogateescape").rstrip("\n")
    except subprocess.CalledProcessError:
        return ""


def git_root(cwd):
    top = run_git(["rev-parse", "--show-toplevel"], cwd)
    return Path(top) if top else Path(cwd).resolve()


def worktree_slug(cwd):
    root = git_root(cwd).resolve()
    digest = hashlib.sha1(str(root).encode("utf-8")).hexdigest()[:12]
    return f"{root.name}--{digest}"


def agent_context_home():
    configured = os.environ.get("AGENT_CONTEXT_HOME", "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".agents"


def session_id():
    value = (
        os.environ.get("AGENT_SESSION_ID")
        or os.environ.get("SESSION_ID")
        or os.environ.get("CODEX_THREAD_ID")
    )
    if value:
        return value
    seed = f"{os.getppid()}:{os.getcwd()}"
    return "local-" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]


def now():
    return int(time.time())


def timestamp(epoch):
    return time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(epoch))


def context_dir(cwd, explicit_project=None):
    root = agent_context_home()
    slug = explicit_project or worktree_slug(cwd)
    context_root = (root / "project-context").resolve()
    path = (context_root / slug).resolve()
    if slug in {".", ".."} or Path(slug).name != slug or path.parent != context_root:
        raise SystemExit("error: project slug must name a single directory inside project-context")
    path.mkdir(parents=True, exist_ok=True)
    return slug, path


def collab_file(cwd, explicit_project=None):
    slug, directory = context_dir(cwd, explicit_project)
    return slug, directory / "collab.json"


@contextlib.contextmanager
def state_lock(path):
    lock_path = path.with_suffix(path.suffix + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("w", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def load_state(path):
    if not path.exists():
        return {"version": STATE_VERSION, "sessions": {}}
    try:
        with path.open("r", encoding="utf-8") as handle:
            state = json.load(handle)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"error: invalid collab state {path}: {exc}")
    if not isinstance(state, dict):
        raise SystemExit(f"error: invalid collab state {path}: root must be an object")
    state.setdefault("version", 1)
    state.setdefault("sessions", {})
    return state


def save_state(path, state):
    state["version"] = STATE_VERSION
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
    tmp.replace(path)


def normalize_path(path, root):
    root = root.resolve()
    candidate = (root / path).resolve()
    return candidate.relative_to(root).as_posix() if candidate.is_relative_to(root) else candidate.as_posix()


def file_path(root, rel_path):
    candidate = Path(rel_path)
    if candidate.is_absolute():
        return candidate
    return root / rel_path


def prune_expired(state):
    current = now()
    sessions = state.get("sessions", {})
    expired = [
        sid for sid, info in sessions.items()
        if isinstance(info, dict) and int(info.get("lease_expires_at_epoch", 0) or 0) < current
    ]
    for sid in expired:
        sessions.pop(sid, None)
    return expired


def session_record(state, sid, lease_seconds):
    sessions = state.setdefault("sessions", {})
    record = sessions.setdefault(sid, {})
    current = now()
    record.setdefault("session_id", sid)
    record.setdefault("task", os.environ.get("AGENT_TASK") or os.environ.get("CODEX_TASK", "未登记任务"))
    record.setdefault("owned_paths", [])
    record.setdefault("owned_claims", [])
    record["status"] = "in_progress"
    record["updated_at_epoch"] = current
    record["updated_at"] = timestamp(current)
    record["lease_seconds"] = lease_seconds
    record["lease_expires_at_epoch"] = current + lease_seconds
    record["lease_expires_at"] = timestamp(current + lease_seconds)
    return record


def read_lines(root, rel_path):
    path = file_path(root, rel_path)
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        return None


def hash_lines(lines, start, end):
    if lines is None:
        return ""
    if start < 1 or end < start or start > len(lines):
        return ""
    snippet = "\n".join(lines[start - 1:min(end, len(lines))])
    return hashlib.sha1(snippet.encode("utf-8")).hexdigest()[:16]


def git_blob_oid(root, rel_path):
    if Path(rel_path).is_absolute():
        return ""
    return run_git(["rev-parse", f"HEAD:{rel_path}"], root)


def parse_lines_specs(values):
    ranges = []
    for raw in values or []:
        for item in raw.split(","):
            item = item.strip()
            if not item:
                continue
            match = re.fullmatch(r"(\d+)(?::(\d+))?", item)
            if not match:
                raise SystemExit(f"error: invalid --lines value: {raw}; expected start:end")
            start = int(match.group(1))
            end = int(match.group(2) or match.group(1))
            if end < start:
                raise SystemExit(f"error: invalid --lines value: {raw}; end before start")
            ranges.append({"start": start, "end": end})
    return ranges


def parse_symbol_specs(values):
    symbols = []
    for raw in values or []:
        item = raw.strip()
        if not item:
            continue
        parts = item.split(":")
        if len(parts) == 1:
            kind, name, start, end = "", parts[0], None, None
        elif len(parts) == 2:
            kind, name, start, end = parts[0], parts[1], None, None
        elif len(parts) == 4 and parts[2].isdigit() and parts[3].isdigit():
            kind, name, start, end = parts[0], parts[1], int(parts[2]), int(parts[3])
        else:
            raise SystemExit(
                f"error: invalid --symbol value: {raw}; expected name, kind:name, or kind:name:start:end"
            )
        symbol = {"kind": kind, "name": name}
        if start is not None:
            if end < start:
                raise SystemExit(f"error: invalid --symbol value: {raw}; end before start")
            symbol["start"] = start
            symbol["end"] = end
        symbols.append(symbol)
    return symbols


def claim_has_precision(claim):
    if claim.get("mode") == "file":
        return True
    if claim.get("ranges"):
        return True
    return any("start" in symbol and "end" in symbol for symbol in claim.get("symbols", []) or [])


def make_claim(path, args, root):
    ranges = parse_lines_specs(args.lines)
    symbols = parse_symbol_specs(args.symbols)
    mode = args.mode
    if mode == "auto":
        mode = "scoped" if (ranges or symbols or args.intent or args.intent_type) else "file"
    if mode == "file" and (ranges or symbols):
        raise SystemExit("error: --mode file cannot be combined with --lines or --symbol")
    lines = read_lines(root, path)
    blob_oid = git_blob_oid(root, path)
    enriched_ranges = []
    for item in ranges:
        enriched_ranges.append({
            **item,
            "content_hash": hash_lines(lines, item["start"], item["end"]),
            "blob_oid": blob_oid,
        })
    enriched_symbols = []
    for symbol in symbols:
        enriched = dict(symbol)
        if "start" in enriched and "end" in enriched:
            enriched["content_hash"] = hash_lines(lines, enriched["start"], enriched["end"])
            enriched["blob_oid"] = blob_oid
        enriched_symbols.append(enriched)
    seed = json.dumps([path, mode, enriched_ranges, enriched_symbols, args.intent, args.intent_type, now()], sort_keys=True)
    return {
        "id": hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12],
        "path": path,
        "mode": mode,
        "ranges": enriched_ranges,
        "symbols": enriched_symbols,
        "intent": {
            "summary": args.intent or "",
            "type": args.intent_type or "",
        },
        "created_at_epoch": now(),
        "created_at": timestamp(now()),
    }


def legacy_claim(path):
    return {
        "id": f"legacy-{hashlib.sha1(path.encode('utf-8')).hexdigest()[:12]}",
        "path": path,
        "mode": "file",
        "ranges": [],
        "symbols": [],
        "intent": {"summary": "legacy file claim", "type": ""},
        "legacy": True,
    }


def claims_for_session(info):
    if not isinstance(info, dict):
        return []
    claims = info.get("owned_claims", []) or []
    if claims:
        return [claim for claim in claims if isinstance(claim, dict) and claim.get("path")]
    return [legacy_claim(path) for path in info.get("owned_paths", []) or []]


def all_claims(state):
    claims = []
    for sid, info in state.get("sessions", {}).items():
        for claim in claims_for_session(info):
            claims.append((sid, claim))
    return claims


def all_claim_paths(info):
    return sorted(dict.fromkeys([claim["path"] for claim in claims_for_session(info)]))


def ranges_overlap(left, right):
    return int(left["start"]) <= int(right["end"]) and int(right["start"]) <= int(left["end"])


def claim_ranges(claim):
    ranges = list(claim.get("ranges", []) or [])
    for symbol in claim.get("symbols", []) or []:
        if "start" in symbol and "end" in symbol:
            ranges.append({"start": int(symbol["start"]), "end": int(symbol["end"])})
    return ranges


def matching_symbols(left, right):
    matches = []
    for left_symbol in left.get("symbols", []) or []:
        for right_symbol in right.get("symbols", []) or []:
            if not left_symbol.get("name") or not right_symbol.get("name"):
                continue
            if left_symbol.get("name") != right_symbol.get("name"):
                continue
            if left_symbol.get("kind") and right_symbol.get("kind") and left_symbol.get("kind") != right_symbol.get("kind"):
                continue
            matches.append(left_symbol.get("name"))
    return matches


def high_risk_type(claim):
    return (claim.get("intent") or {}).get("type") in HIGH_RISK_INTENT_TYPES


def compare_claims(requested, existing):
    if requested.get("path") != existing.get("path"):
        return None
    if requested.get("mode") == "advisory" or existing.get("mode") == "advisory":
        return ("warning", "same file but at least one claim is advisory")
    if requested.get("mode") == "file" or existing.get("mode") == "file":
        return ("conflict", "file-level claim overlaps scoped claim")
    for left_range in claim_ranges(requested):
        for right_range in claim_ranges(existing):
            if ranges_overlap(left_range, right_range):
                return ("conflict", f"line range overlaps {left_range['start']}:{left_range['end']}")
    symbols = matching_symbols(requested, existing)
    if symbols:
        return ("conflict", f"symbol overlaps {', '.join(sorted(set(symbols)))}")
    if high_risk_type(requested) or high_risk_type(existing):
        return ("warning", "same file with high-risk semantic intent")
    if not claim_has_precision(requested) or not claim_has_precision(existing):
        return ("warning", "same file but at least one scoped claim has no precise range")
    return None


def stale_reasons(root, claim):
    reasons = []
    lines = read_lines(root, claim["path"])
    if lines is None:
        return ["file missing"]
    for item in claim.get("ranges", []) or []:
        expected = item.get("content_hash", "")
        if expected and hash_lines(lines, int(item["start"]), int(item["end"])) != expected:
            reasons.append(f"lines {item['start']}:{item['end']} content changed")
    for symbol in claim.get("symbols", []) or []:
        if "start" not in symbol or "end" not in symbol:
            continue
        expected = symbol.get("content_hash", "")
        if expected and hash_lines(lines, int(symbol["start"]), int(symbol["end"])) != expected:
            reasons.append(f"symbol {symbol.get('name', '')} lines {symbol['start']}:{symbol['end']} content changed")
    return reasons


def format_range(item):
    return f"{item['start']}:{item['end']}"


def format_symbol(item):
    prefix = f"{item.get('kind')}:" if item.get("kind") else ""
    suffix = f":{item['start']}:{item['end']}" if "start" in item and "end" in item else ""
    return f"{prefix}{item.get('name', '')}{suffix}"


def format_claim(claim):
    ranges = ",".join(format_range(item) for item in claim.get("ranges", []) or []) or "-"
    symbols = ",".join(format_symbol(item) for item in claim.get("symbols", []) or []) or "-"
    intent = claim.get("intent") or {}
    intent_type = intent.get("type") or "-"
    summary = intent.get("summary") or "-"
    return f"{claim['path']} mode={claim.get('mode', 'file')} lines={ranges} symbols={symbols} intent_type={intent_type} intent={summary}"


def command_status(args):
    cwd = Path(args.workdir).resolve()
    root = git_root(cwd)
    slug, path = collab_file(cwd, args.project)
    with state_lock(path):
        state = load_state(path)
        expired = prune_expired(state)
        if expired:
            save_state(path, state)

    print(f"project_slug: {slug}")
    print(f"worktree_root: {root}")
    print(f"collab_file: {path}")
    print(f"schema_version: {state.get('version', 1)}")
    print(f"status: {'empty' if not state.get('sessions') else 'ok'}")
    if expired:
        print(f"reaped_expired_sessions: {', '.join(expired)}")
    for sid, info in sorted(state.get("sessions", {}).items()):
        claims = claims_for_session(info)
        stale = [(claim, stale_reasons(root, claim)) for claim in claims]
        stale = [(claim, reasons) for claim, reasons in stale if reasons]
        print()
        print(f"[{sid}]")
        print(f"task: {info.get('task', '')}")
        print(f"status: {info.get('status', '')}")
        print(f"owned_paths: {', '.join(all_claim_paths(info)) or '无'}")
        if args.verbose:
            print("owned_claims:")
            for claim in claims:
                print(f"- {format_claim(claim)}")
            if not claims:
                print("- 无")
        print(f"stale_claims: {len(stale)}")
        if args.verbose and stale:
            for claim, reasons in stale:
                print(f"- {claim.get('path')}: {'; '.join(reasons)}")
        print(f"updated_at: {info.get('updated_at', '')}")
        print(f"lease_expires_at: {info.get('lease_expires_at', '')}")


def command_claim(args):
    cwd = Path(args.workdir).resolve()
    root = git_root(cwd)
    slug, path = collab_file(cwd, args.project)
    sid = args.session_id or session_id()
    requested_paths = [normalize_path(item, root) for item in args.paths]
    requires_single_path = bool(args.lines or args.symbols or args.mode in {"scoped", "advisory"})
    if requires_single_path and len(requested_paths) != 1:
        raise SystemExit("error: range, symbol, scoped, or advisory claims require exactly one path")
    requested_claims = [make_claim(item, args, root) for item in requested_paths]

    with state_lock(path):
        state = load_state(path)
        prune_expired(state)
        conflicts = []
        warnings = []
        for requested in requested_claims:
            for owner_sid, existing in all_claims(state):
                if owner_sid == sid:
                    continue
                result = compare_claims(requested, existing)
                if not result:
                    continue
                level, reason = result
                entry = (requested["path"], owner_sid, reason)
                if level == "conflict":
                    conflicts.append(entry)
                else:
                    warnings.append(entry)

        if conflicts:
            print(f"project_slug: {slug}")
            print(f"worktree_root: {root}")
            print(f"collab_file: {path}")
            print("status: conflict")
            for item, owner_id, reason in conflicts:
                print(f"conflict: {item} owned_by {owner_id} reason={reason}")
            for item, owner_id, reason in warnings:
                print(f"warning: {item} owned_by {owner_id} reason={reason}")
            return 2

        record = session_record(state, sid, args.lease_seconds)
        existing_claims = claims_for_session(record)
        claim_keys = {
            json.dumps([
                claim.get("path"),
                claim.get("mode"),
                claim.get("ranges", []),
                claim.get("symbols", []),
                claim.get("intent", {}),
            ], sort_keys=True)
            for claim in existing_claims
        }
        for claim in requested_claims:
            key = json.dumps([
                claim.get("path"),
                claim.get("mode"),
                claim.get("ranges", []),
                claim.get("symbols", []),
                claim.get("intent", {}),
            ], sort_keys=True)
            if key not in claim_keys:
                existing_claims.append(claim)
                claim_keys.add(key)
        record["owned_claims"] = existing_claims
        record["owned_paths"] = all_claim_paths(record)
        if args.task:
            record["task"] = args.task
        save_state(path, state)

    print(f"project_slug: {slug}")
    print(f"worktree_root: {root}")
    print(f"collab_file: {path}")
    print(f"session_id: {sid}")
    print("status: warning" if warnings else "status: ok")
    print(f"claimed_paths: {', '.join(requested_paths)}")
    for claim in requested_claims:
        print(f"claimed: {format_claim(claim)}")
    for item, owner_id, reason in warnings:
        print(f"warning: {item} owned_by {owner_id} reason={reason}")
    return 0


def command_release(args):
    cwd = Path(args.workdir).resolve()
    root = git_root(cwd)
    slug, path = collab_file(cwd, args.project)
    sid = args.session_id or session_id()
    with state_lock(path):
        state = load_state(path)
        sessions = state.setdefault("sessions", {})
        if sid not in sessions:
            print(f"project_slug: {slug}")
            print(f"worktree_root: {root}")
            print(f"collab_file: {path}")
            print(f"session_id: {sid}")
            print("status: empty")
            return 0

        if args.paths:
            release_paths = {normalize_path(item, root) for item in args.paths}
            current_claims = claims_for_session(sessions[sid])
            remaining = [claim for claim in current_claims if claim["path"] not in release_paths]
            if remaining:
                sessions[sid]["owned_claims"] = remaining
                sessions[sid]["owned_paths"] = sorted({claim["path"] for claim in remaining})
            else:
                sessions.pop(sid, None)
        else:
            sessions.pop(sid, None)
        save_state(path, state)
    print(f"project_slug: {slug}")
    print(f"worktree_root: {root}")
    print(f"collab_file: {path}")
    print(f"session_id: {sid}")
    print("status: ok")
    print("message: released")
    return 0


def git_dirty_paths(root):
    output = run_git_preserve(["status", "--porcelain=v1", "-z", "-uall", "--no-renames"], root)
    return sorted({record[3:] for record in output.split("\0") if record})


def parse_diff_hunks(output):
    hunks = []
    current_path = None
    old_path = None
    for line in output.splitlines():
        if line.startswith("--- a/"):
            old_path = line[6:].removesuffix("\t")
            continue
        if line.startswith("+++ "):
            raw = line[4:].removesuffix("\t")
            if raw == "/dev/null":
                current_path = old_path
            elif raw.startswith("b/"):
                current_path = raw[2:]
            else:
                current_path = raw
            continue
        if not current_path or not line.startswith("@@ "):
            continue
        match = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
        if not match:
            continue
        start = int(match.group(3))
        length = int(match.group(4) or "1")
        if length == 0:
            start = int(match.group(1))
            length = int(match.group(2) or "1")
        end = start + length - 1
        hunks.append({"path": current_path, "start": start, "end": end})
    return hunks


def git_diff_hunks(root):
    outputs = [
        run_git(["-c", "core.quotepath=false", "diff", "--no-ext-diff", "--no-renames", "--unified=0", "--no-color", "--"], root),
        run_git(["-c", "core.quotepath=false", "diff", "--cached", "--no-ext-diff", "--no-renames", "--unified=0", "--no-color", "--"], root),
    ]
    hunks = []
    for output in outputs:
        hunks.extend(parse_diff_hunks(output))
    return hunks


def hunk_covered_by_claims(hunk, claims):
    ranges = []
    for claim in claims:
        if hunk["path"] != claim.get("path"):
            continue
        if claim.get("mode") == "file":
            return True
        ranges.extend((int(item["start"]), int(item["end"])) for item in claim_ranges(claim))
    first_uncovered = int(hunk["start"])
    for start, end in sorted(ranges):
        if start > first_uncovered:
            break
        first_uncovered = max(first_uncovered, end + 1)
        if first_uncovered > int(hunk["end"]):
            return True
    return False


def command_preflight(args):
    cwd = Path(args.workdir).resolve()
    root = git_root(cwd)
    slug, path = collab_file(cwd, args.project)
    state = load_state(path)
    prune_expired(state)
    sid = args.session_id or session_id()
    current_info = (state.get("sessions", {}).get(sid, {}) or {})
    current_claims = claims_for_session(current_info)
    owned = set(all_claim_paths(current_info))
    dirty = set(git_dirty_paths(root))
    owned_dirty = sorted(dirty & owned)
    external_dirty = sorted(dirty - owned)
    declared_clean = sorted(owned - dirty)
    hunks = git_diff_hunks(root)
    out_of_scope_hunks = []
    for hunk in hunks:
        if hunk["path"] not in owned:
            continue
        if hunk_covered_by_claims(hunk, current_claims):
            continue
        out_of_scope_hunks.append(hunk)
    stale = [(claim, stale_reasons(root, claim)) for claim in current_claims]
    stale = [(claim, reasons) for claim, reasons in stale if reasons]

    print(f"project_slug: {slug}")
    print(f"worktree_root: {root}")
    print(f"collab_file: {path}")
    print(f"session_id: {sid}")
    print(f"git_root: {root}")
    print()
    print("owned_dirty_paths:")
    for item in owned_dirty:
        print(f"- {item}")
    if not owned_dirty:
        print("- 无")
    print()
    print("declared_owned_but_clean:")
    for item in declared_clean:
        print(f"- {item}")
    if not declared_clean:
        print("- 无")
    print()
    print("external_dirty_paths:")
    for item in external_dirty:
        print(f"- {item}")
    if not external_dirty:
        print("- 无")
    print()
    print("out_of_scope_dirty_hunks:")
    for hunk in out_of_scope_hunks:
        print(f"- {hunk['path']}:{hunk['start']}:{hunk['end']}")
    if not out_of_scope_hunks:
        print("- 无")
    print()
    print("stale_claims:")
    for claim, reasons in stale:
        print(f"- {claim.get('path')}: {'; '.join(reasons)}")
    if not stale:
        print("- 无")
    print()
    if external_dirty:
        print("attribution: mixed-worktree")
        print("message: 当前测试环境包含其他会话或未声明改动；若失败涉及 external_dirty_paths，不能直接归因本会话。")
    elif out_of_scope_hunks:
        print("attribution: out-of-scope")
        print("message: 当前存在已声明文件内的未声明行范围改动；测试失败需优先回查 out_of_scope_dirty_hunks。")
    else:
        print("attribution: owned-or-clean")
        print("message: 当前 dirty paths 均已由本会话声明；测试失败可优先回查本会话改动。")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(description="Lightweight Codex shared-worktree collaboration helper.")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--project", default=None, help="override project slug")
    common.add_argument("--workdir", default=os.getcwd(), help="working directory used to resolve project")
    common.add_argument("--session-id", default=None, help="override session id")
    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", parents=[common])
    status.add_argument("--verbose", action="store_true", help="show range/symbol/intent claims")

    claim = sub.add_parser("claim", parents=[common])
    claim.add_argument("paths", nargs="+")
    claim.add_argument("--task", default="")
    claim.add_argument("--lease-seconds", type=int, default=DEFAULT_LEASE_SECONDS)
    claim.add_argument("--lines", action="append", default=[], help="line range, e.g. 120:180; repeatable")
    claim.add_argument("--symbol", dest="symbols", action="append", default=[], help="name, kind:name, or kind:name:start:end")
    claim.add_argument("--intent", default="", help="human-readable semantic change summary")
    claim.add_argument("--intent-type", choices=sorted(INTENT_TYPES), default="", help="semantic change category")
    claim.add_argument("--mode", choices=["auto", "file", "scoped", "advisory"], default="auto")

    release = sub.add_parser("release", parents=[common])
    release.add_argument("paths", nargs="*")

    sub.add_parser("test-preflight", parents=[common])
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "status":
        return command_status(args)
    if args.command == "claim":
        return command_claim(args)
    if args.command == "release":
        return command_release(args)
    if args.command == "test-preflight":
        return command_preflight(args)
    parser.error(f"unknown command: {args.command}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
