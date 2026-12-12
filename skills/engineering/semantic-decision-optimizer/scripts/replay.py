"""Replay one independent classification per case. No network or writes."""

import argparse
import json
import math
from pathlib import Path


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON key")
        obj[key] = value
    return obj


def number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def route(result, allowed, threshold):
    confidence = result.get("confidence")
    choice = result.get("choice")
    if (result.get("status", "ok") == "ok" and result.get("isError", False) is False
            and result.get("needs_review") is False and choice in allowed
            and number(confidence) and threshold <= confidence <= 1):
        return choice
    return None


def evaluate(data, threshold):
    if not number(threshold) or threshold > 1:
        raise ValueError("threshold must be in [0, 1]")
    if not isinstance(data, dict):
        raise ValueError("expected an object")
    labels, other, cases = data.get("labels"), data.get("review_label"), data.get("cases")
    if (not isinstance(labels, list) or not 2 <= len(labels) <= 12
            or not all(isinstance(x, str) and x.strip() for x in labels)
            or len({label.strip() for label in labels}) != len(labels) or other not in labels):
        raise ValueError("provide distinct labels including the review label")
    if not isinstance(cases, list) or not cases:
        raise ValueError("provide at least one case")
    allowed = [label for label in labels if label != other]
    seen_ids = set()
    routes, costs, times = {}, [], []
    wrong = missed = unsafe = eligible = 0
    for case in cases:
        if not isinstance(case, dict) or "expected" not in case:
            raise ValueError("each case needs an expected label or explicit null")
        key, expected, result = case.get("id"), case["expected"], case.get("result")
        if not isinstance(key, str) or not key.strip() or key.strip() in seen_ids:
            raise ValueError("missing or duplicate request id")
        seen_ids.add(key.strip())
        if expected is not None and expected not in allowed:
            raise ValueError("unknown expected label (use null for review)")
        if not isinstance(result, dict):
            raise ValueError("expected a result object")
        choice = route(result, allowed, threshold)
        routes[key] = choice
        eligible += expected is not None
        wrong += choice is not None and choice != expected
        missed += expected is not None and choice is None
        unsafe += expected is None and choice is not None
        for value, samples in ((result.get("cost_usd"), costs), (case.get("end_to_end_ms"), times)):
            if value is not None:
                if not number(value):
                    raise ValueError("cost and duration must be finite and nonnegative")
                samples.append(value)

    total = len(routes)
    accepted = sum(choice is not None for choice in routes.values())
    return {
        "threshold": threshold, "routes": routes, "total": total, "accepted": accepted,
        "unsafe": unsafe, "wrong_rate": wrong / accepted if accepted else None,
        "miss_rate": missed / eligible if eligible else None,
        "review_rate": (total - accepted) / total,
        "cost_count": len(costs), "known_cost_usd": math.fsum(costs),
        "cost_usd": math.fsum(costs) if len(costs) == total else None,
        "time_count": len(times),
        "p95_end_to_end_ms": sorted(times)[math.ceil(0.95 * total) - 1] if len(times) == total else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--threshold", required=True, type=float)
    args = parser.parse_args()
    try:
        data = json.loads(args.file.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        report = evaluate(data, args.threshold)
        print(json.dumps(report, allow_nan=False))
    except (OSError, ValueError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
