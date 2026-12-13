"""Plan or replay up to two System One batches offline. Never invoke a skill."""

import argparse
import hashlib
import json
import sys
from pathlib import Path


def text(value):
    return isinstance(value, str) and bool(value.strip())


def number(value):
    return type(value) in (float, int) and 0 <= value <= sys.float_info.max


def validate(spec):
    if (not isinstance(spec, dict) or spec.keys() - {"task", "candidates", "threshold"}
            or not text(spec.get("task"))):
        raise ValueError("expected task, candidates and optional threshold")
    threshold = spec.get("threshold", 0.8)
    candidates = spec.get("candidates")
    if not number(threshold) or not 0.8 <= threshold <= 1:
        raise ValueError("threshold must be in [0.8, 1]")
    if not isinstance(candidates, list) or len(candidates) > 6:
        raise ValueError("expected at most six candidates")
    indexed = {}
    fields = {"id", "description", "allowed", "requires", "after", "counterexample"}
    for row in candidates:
        if (not isinstance(row, dict) or row.keys() - fields or not text(row.get("id"))
                or row["id"].strip() != row["id"] or row["id"] in indexed
                or not text(row.get("description")) or type(row.get("allowed", True)) is not bool
                or not isinstance(row.get("counterexample", ""), str)):
            raise ValueError("invalid or duplicate candidate")
        indexed[row["id"]] = row
    for row in candidates:
        for field in ("requires", "after"):
            refs = row.get(field, [])
            if not isinstance(refs, list) or any(not text(key) or key not in indexed for key in refs):
                raise ValueError("unknown dependency")
    return indexed, threshold


def order(indexed, selected):
    pending = {}
    for key in selected:
        row = indexed[key]
        required = set(row.get("requires", []))
        if not required.issubset(selected):
            return None
        pending[key] = required | set(row.get("after", [])).intersection(selected)
    ordered = []
    while pending:
        ready = next((key for key, deps in pending.items() if deps.issubset(ordered)), None)
        if ready is None:
            return None
        ordered.append(ready)
        del pending[ready]
    return ordered


def batch(spec, rows, check):
    # Bind receipts to this version, round and local constraints without forwarding the full spec.
    raw = json.dumps(["v1", spec, check, [row["id"] for row in rows]], sort_keys=True, ensure_ascii=False)
    token = hashlib.sha256(raw.encode()).hexdigest()[:20]
    questions = []
    for index, row in enumerate(rows):
        if check:
            claim = f"任务符合以下排除条件，因而应排除该能力。排除条件为「{row['counterexample']}」"
        else:
            claim = "完成任务明确要求的至少一个交付项需要该能力，仅有主题相关性不算需要。"
        questions.append({"id": f"q{index}", "proposition": f"能力「{row['description']}」。{claim}"})
    item = {"id": ("check" if check else "need") + token,
            "state": spec["task"], "questions": questions}
    return {"items": [item], "parallelism": 1}


def first_wave(row):
    return type(row.get("wave")) is int and row["wave"] == 1


def answers(reply, request, threshold):
    if not isinstance(reply, dict) or reply.get("isError", False) is not False:
        raise ValueError("tool_error")
    data = reply.get("structuredContent", reply)
    if not isinstance(data, dict) or not isinstance(data.get("items"), list) or len(data["items"]) != 1:
        raise ValueError("invalid_batch")
    item = data["items"][0]
    expected = request["items"][0]
    if not isinstance(item, dict) or item.get("id") != expected["id"]:
        raise ValueError("mismatched_batch")
    receipts = item.get("receipts")
    if (type(data.get("calls")) is not int or data["calls"] != 1
            or not isinstance(receipts, list) or len(receipts) != 1 or not isinstance(receipts[0], dict)):
        raise ValueError("check_usage")
    record = receipts[0]
    cost = record.get("cost_usd")
    if (not number(cost) or any(not number(data.get(key)) or data[key] != cost
                                for key in ("cost_usd", "known_cost_usd"))
            or record.get("status") != "ok" or item.get("advice") == "check_usage"):
        raise ValueError("check_usage")
    http = record.get("http_status", 200)
    if (type(http) is not int or not 200 <= http < 300
            or not number(data.get("elapsed_ms")) or not number(record.get("elapsed_ms"))
            or not first_wave(record) or data.get("needs_review") is not False
            or item.get("status") != "ok" or item.get("advice") != "assist"
            or item.get("needs_review") is not False or not isinstance(item.get("results"), list)):
        raise ValueError("batch_review")
    found = {}
    for result in item["results"]:
        if not isinstance(result, dict):
            raise ValueError("invalid_result")
        key = result.get("id")
        confidence, probability = result.get("confidence"), result.get("p_yes")
        if (not text(key) or key in found or result.get("status") != "ok" or not first_wave(result)
                or result.get("needs_review") is not False or not text(result.get("model"))
                or not number(confidence) or not threshold <= confidence <= 1
                or not number(probability) or probability > 1
                or max(probability, 1 - probability) < threshold
                or result.get("answer") is not (probability > 0.5)):
            raise ValueError("result_review")
        found[key] = result["answer"]
    ids = [question["id"] for question in expected["questions"]]
    if set(ids) != found.keys():
        raise ValueError("mismatched_questions")
    models = {result["model"] for result in item["results"]}
    if len(models) != 1:
        raise ValueError("model_changed")
    return [found[key] for key in ids], models.pop()


def decision(status, reason, selected=None, **extra):
    return {"status": status, "reason": reason, "selected": selected or [], **extra}


def stop(reason, extra_replies, selected=None):
    if extra_replies:
        return decision("review", "unexpected_replies")
    return decision("stop", reason, selected)


def step(spec, replies=(), *, first_only=False):
    """Return a batch proposal or a terminal decision. Only suggest is a complete route."""
    indexed, threshold = validate(spec)
    if not isinstance(replies, (tuple, list)) or len(replies) > 2:
        return decision("review", "unexpected_replies")
    eligible = [row for row in indexed.values() if row.get("allowed", True)]
    if not eligible:
        return stop("no_candidates", replies)
    first = batch(spec, eligible, False)
    if not replies:
        return decision("ask", "necessity", arguments=first)
    try:
        votes, model = answers(replies[0], first, threshold)
        selected = order(indexed, [row["id"] for row, yes in zip(eligible, votes) if yes])
        if selected is None:
            return decision("review", "dependency_conflict")
        if not selected:
            return stop("none_needed", replies[1:])
        if first_only:
            if len(replies) > 1:
                return decision("review", "unexpected_replies")
            return decision("preview", "first_only", selected)
        rows = [indexed[key] for key in selected]
        seen = [spec["task"], *(row["description"] for row in eligible)]
        for row in rows:
            boundary = row.get("counterexample", "").strip()
            if not boundary or any(boundary in old for old in seen):
                return stop("no_new_evidence", replies[1:], selected)
        second = batch(spec, rows, True)
        if len(replies) == 1:
            return decision("ask", "counterexample", selected, arguments=second)
        excluded, check_model = answers(replies[1], second, threshold)
        if model != check_model:
            return decision("review", "model_changed")
        if any(excluded):
            return decision("review", "counterexample_matched")
        return decision("suggest", "checked", selected)
    except ValueError as exc:
        return decision("review", str(exc))


# The host confirms that this relative order fits the requested deliverables.
MAINTENANCE = {
    "bug-diagnostician": "Investigate the root cause of an intermittent or unclear failure",
    "design-reviewer": "Review or critique a proposed technical design",
    "test-first-developer": "Begin implementation with failing tests (test-driven development)",
    "technical-proposal-writer": "Draft a technical proposal or RFC",
}


def maintenance(data, replies=()):
    """One advisory batch for an approved, ordered maintenance bundle."""
    if (not isinstance(data, dict) or set(data) != {"task", "available", "approved", "ordered_bundle"}
            or not text(data["task"]) or data["approved"] is not True
            or data["ordered_bundle"] is not True):
        return decision("review", "scope")
    names = data["available"]
    if (not isinstance(names, list) or not 2 <= len(names) <= len(MAINTENANCE)
            or not all(text(name) and name in MAINTENANCE for name in names)
            or len(set(names)) != len(names) or len(replies) > 1):
        return decision("review", "check_candidates_or_receipts")
    priority = [name for name in MAINTENANCE if name in names]
    candidates = [dict(id=name, description=MAINTENANCE[name], after=priority[:priority.index(name)])
                  for name in names]
    result = step(dict(task=data["task"], candidates=candidates), replies, first_only=True)
    if result["status"] in ("stop", "preview") and len(result["selected"]) < 2:
        return decision("review", "incomplete_bundle")
    return result


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--maintenance", action="store_true",
                       help="preview one approved multi-skill maintenance request")
    modes.add_argument("--first-only", action="store_true",
                        help="preview the ordered first round without proposing a follow-up")
    parser.add_argument("spec", type=Path)
    parser.add_argument("replies", type=Path, nargs="*")
    args = parser.parse_args()
    try:
        spec, *replies = [json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
                          for path in [args.spec, *args.replies]]
        result = maintenance(spec, replies) if args.maintenance else step(spec, replies, first_only=args.first_only)
        print(json.dumps(result, allow_nan=False))
    except (OSError, ValueError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
