#!/usr/bin/env python3
"""Check a handoff snapshot offline. No dispatch, registration, or remote checks."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys


IDENTITY = {"project", "session", "owner", "item", "version"}
STATES = {"new", "sent", "timeout", "unknown", "accepted", "completed"}


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def valid_id(value):
    placeholders = ("unknown", "null", "none", "n/a", "na", "tbd", "pending", "未知", "未验证", "?", "-")
    return value is None or (isinstance(value, str) and value and value == value.strip()
                             and value.isprintable() and value.casefold() not in placeholders)


def validate(row):
    if not isinstance(row, dict) or set(row) - {"target", "matches", "writers", "state", "receipt"}:
        raise ValueError("invalid row")
    target, matches, writers, state = row["target"], row["matches"], row["writers"], row["state"]
    if not isinstance(state, str) or state not in STATES:
        raise ValueError("invalid state")
    if not isinstance(writers, list) or not all(map(valid_id, writers)) or not isinstance(matches, list):
        raise ValueError("invalid lookup")
    for identity in [target, *matches]:
        if not isinstance(identity, dict) or identity.keys() != IDENTITY or not all(map(valid_id, identity.values())):
            raise ValueError("invalid identity")
    if "receipt" in row:
        receipt = row["receipt"]
        allowed = IDENTITY | {"ref"}
        if state == "completed":
            allowed.add("result")
        if state not in ("accepted", "completed") or not isinstance(receipt, dict) or receipt.keys() - allowed:
            raise ValueError("unexpected receipt")
        if not all(map(valid_id, receipt.values())):
            raise ValueError("invalid receipt")


def check_item(row, duplicate):
    target, state = row["target"], row["state"]
    reasons = []
    if None in target.values():
        reasons.append("unknown_identity")
    if duplicate:
        reasons.append("duplicate_item")
    if len(row["matches"]) != 1:
        reasons.append("no_unique_match")
    elif row["matches"][0] != target:
        reasons.append("identity_changed")
    if row["writers"]:
        reasons.append("active_writer")
    if state in ("sent", "timeout", "unknown"):
        reasons.append(state)
    if state in ("accepted", "completed"):
        receipt = row.get("receipt", {})
        if not receipt.get("ref") or any(receipt.get(k) != v for k, v in target.items()):
            reasons.append("missing_or_mismatched_receipt")
        if state == "completed" and not receipt.get("result"):
            reasons.append("missing_result")
    status = "ready" if state == "new" else state
    return {"status": "reconcile" if reasons else status, "reasons": reasons}


def check_handoff(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a nonempty array")
    keys = []
    for row in rows:
        validate(row)
        # A new head or a different destination cannot turn a retry into new work.
        keys.append((row["target"]["project"], row["target"]["item"]))
    counts = Counter(keys)
    items = [dict(index=i, **check_item(row, counts[keys[i]] > 1)) for i, row in enumerate(rows)]
    statuses = {item["status"] for item in items}
    if "reconcile" in statuses:
        status = "reconcile"
    else:
        status = items[0]["status"] if len(statuses) == 1 else "pending"
    return {"status": status, "items": items}


def read_stdin():
    # Piped JSON is UTF-8 even if the host uses a different console code page.
    if hasattr(sys.stdin, "buffer"):
        return sys.stdin.buffer.read().decode("utf-8")
    return sys.stdin.read()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", help="UTF-8 JSON array or - for stdin")
    args = parser.parse_args(argv)
    try:
        raw = read_stdin() if args.snapshot == "-" else Path(args.snapshot).read_text(encoding="utf-8")
        report = check_handoff(json.loads(raw, object_pairs_hook=unique_object))
    except (OSError, ValueError, KeyError, RecursionError):
        print("Invalid handoff snapshot. Check input, fields and unique JSON keys.", file=sys.stderr)
        return 2
    print(json.dumps(report))
    return int(report["status"] == "reconcile")


if __name__ == "__main__":
    sys.exit(main())
