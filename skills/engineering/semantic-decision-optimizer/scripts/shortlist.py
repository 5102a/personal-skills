"""Prepare an offline shortlist for a reviewer. Never selects or executes an action."""

import argparse
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from route import number, text, unique_object
from strategy import plan


def labels(values):
    return (isinstance(values, list) and 2 <= len(values) <= 12
            and all(text(v) and v.strip() == v for v in values) and len(set(values)) == len(values))


def receipt(raw):
    if not isinstance(raw, dict) or raw.get("isError", False) is not False:
        raise ValueError("tool_error")
    row = raw.get("structuredContent", raw)
    if not isinstance(row, dict) or not number(row.get("cost_usd")):
        raise ValueError("check_usage")
    if (not text(row.get("model")) or row.get("status", "ok") != "ok"
            or type(row.get("needs_review")) is not bool or not number(row.get("elapsed_ms"))):
        raise ValueError("invalid_result")
    confidence = row.get("confidence")
    if confidence is not None and not (number(confidence) and confidence <= 1):
        raise ValueError("invalid_confidence")
    return row


def weak(row):
    return row["needs_review"] or row.get("confidence") is None or row["confidence"] < .8


def reaches(value, threshold):
    return value >= threshold or math.isclose(value, threshold, rel_tol=1e-12)


def classify(raw, options, limit, other):
    row = receipt(raw)
    probs = row.get("probabilities")
    if (not isinstance(probs, dict) or set(probs) != set(options)
            or any(not number(v) or v > 1 for v in probs.values())
            or not math.isclose(math.fsum(probs.values()), 1, abs_tol=1e-6)):
        raise ValueError("missing_or_invalid_distribution")
    ranked = sorted(options, key=probs.get, reverse=True)
    if row.get("choice") not in options or probs[row["choice"]] != probs[ranked[0]]:
        raise ValueError("inconsistent_choice")
    result = dict(ranked=[dict(label=k, probability=probs[k]) for k in ranked],
                  confidence=row.get("confidence"), top_gap=probs[ranked[0]] - probs[ranked[1]])
    # Pilot cutoffs for an exclusive distribution only. Never cut through a tie.
    for size in range(1, min(limit + 1, len(ranked))):
        mass = math.fsum(probs[k] for k in ranked[:size])
        last = probs[ranked[size - 1]]
        gap = last - probs[ranked[size]]
        if reaches(mass, .8) and reaches(last, .2) and reaches(gap, .15):
            if other in ranked[:size]:
                return dict(result, status="review", candidates=[], reason="other_in_shortlist")
            review = weak(row) or size > 1 or result["top_gap"] == 0
            return dict(result, status="review" if review else "preview", candidates=ranked[:size],
                        mass=mass, boundary_gap=gap, reason="check_candidates" if review else "clear_lead")
    return dict(result, status="review", candidates=[], reason="no_clear_boundary")


def rank(raw, options, levels, limit, minimum, margin):
    if not isinstance(raw, dict) or set(raw) != set(options):
        raise ValueError("missing_rating")
    records = {key: receipt(raw[key]) for key in options}
    if (len({row["model"] for row in records.values()}) != 1
            or any(row.get("levels") != levels or not number(row.get("score"))
                   or row["score"] > len(levels) - 1 for row in records.values())):
        raise ValueError("incomparable_ratings")
    ranked = sorted(options, key=lambda key: records[key]["score"], reverse=True)
    result = dict(ranked=[dict(label=k, score=records[k]["score"], confidence=records[k].get("confidence"))
                          for k in ranked])
    if any(weak(row) for row in records.values()):
        return dict(result, status="review", candidates=[], reason="weak_rating")
    size = min(limit, sum(row["score"] >= minimum for row in records.values()))
    if size and size < len(ranked):
        gap = records[ranked[size - 1]]["score"] - records[ranked[size]]["score"]
        if reaches(gap, margin):
            return dict(result, status="preview", candidates=ranked[:size], boundary_gap=gap,
                        reason="separated_scores")
    return dict(result, status="review", candidates=[], reason="no_clear_boundary")


def summarize(data):
    if not isinstance(data, dict) or not isinstance(data.get("request"), dict):
        raise ValueError("expected request metadata")
    request = data["request"]
    policy = plan(request)
    if policy["status"] != "pilot" or "evaluation" not in policy:
        reason = policy["reason"] if policy["status"] == "local" else "missing_downstream"
        return dict(status="local", candidates=[], reason=reason)
    options, limit = data.get("options"), data.get("limit")
    fields = {"request", "options", "limit", "reply"}
    if (request["shape"] not in ("exclusive", "ranking") or not labels(options)
            or len(options) != request["count"] or type(limit) is not int or not 1 <= limit <= len(options)):
        raise ValueError("expected a candidate limit within the approved option set")
    if request["shape"] == "exclusive":
        fields.add("other")
        if data.get("other") is not None and data["other"] not in options:
            raise ValueError("other must be a known label or null for a closed set")
    else:
        fields.update(("levels", "min_score", "min_gap"))
        if (not labels(data.get("levels")) or not number(data.get("min_score"))
                or data["min_score"] > len(data["levels"]) - 1
                or not number(data.get("min_gap")) or not 0 < data["min_gap"] <= len(data["levels"]) - 1):
            raise ValueError("expected fixed ordered levels, minimum score and positive gap")
    if set(data) != fields:
        raise ValueError("unexpected or missing fields")
    try:
        if request["shape"] == "exclusive":
            return classify(data["reply"], options, limit, data["other"])
        return rank(data["reply"], options, data["levels"], limit, data["min_score"], data["min_gap"])
    except ValueError as error:
        return dict(status="review", candidates=[], reason=str(error))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(summarize(json.loads(args.file.read_text(encoding="utf-8"),
                                             object_pairs_hook=unique_object))))
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
