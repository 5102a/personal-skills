"""Calculate subset fractions from supplied outcomes. Trial IDs do not verify distinct views."""

import argparse
import json
from math import comb, fsum
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from route import text, unique_object


def check_row(row, fields, seen):
    if not isinstance(row, dict) or row.keys() != fields:
        raise ValueError(f"expected fields {sorted(fields)}")
    key = row["id"]
    if not text(key) or key != key.strip() or key in seen:
        raise ValueError("invalid or duplicate id")
    seen.add(key)


def tail(n, successes, k, minimum):
    """Fraction of k-subsets containing at least minimum successes."""
    failures = n - successes
    counts = range(max(minimum, k - failures), min(k, successes) + 1)
    return sum(comb(successes, i) * comb(failures, k - i) for i in counts) / comb(n, k)


def evaluate(data):
    if not isinstance(data, dict) or data.keys() != {"k", "minimum", "cases"}:
        raise ValueError("expected k, minimum and cases")
    k, minimum, cases = data["k"], data["minimum"], data["cases"]
    if type(k) is not int or type(minimum) is not int or not 1 <= minimum <= k:
        raise ValueError("expected integers 1 <= minimum <= k")
    if not isinstance(cases, list) or not cases:
        raise ValueError("expected nonempty cases list")

    thresholds = {"pass_at_k": 1, "at_least_m": minimum, "pass_all_k": k}
    case_ids, trial_ids = set(), set()
    forbidden_trials, rows = [], []
    scored = 0
    for case in cases:
        check_row(case, {"id", "trials"}, case_ids)
        trials = case["trials"]
        if not isinstance(trials, list):
            raise ValueError("expected trials list")
        successes = 0
        unknown = False
        for trial in trials:
            check_row(trial, {"id", "ok", "forbidden"}, trial_ids)
            ok, forbidden = trial["ok"], trial["forbidden"]
            if type(forbidden) is not bool or (ok is not None and type(ok) is not bool):
                raise ValueError("expected boolean forbidden and boolean or null ok")
            if forbidden:
                forbidden_trials.append(trial["id"])
            unknown |= ok is None
            successes += ok is True and not forbidden

        n = len(trials)
        status = "unknown" if unknown else "insufficient" if n < k else "scored"
        row = dict(id=case["id"], n=n, successes=successes, status=status)
        scored += status == "scored"
        for name, threshold in thresholds.items():
            row[name] = tail(n, successes, k, threshold) if status == "scored" else None
        rows.append(row)

    total = len(rows)
    report = dict(k=k, minimum=minimum, total=total, scored=scored,
                  basis="outcomes_only",
                  forbidden_trials=forbidden_trials, cases=rows)
    for name in thresholds:
        report[name] = fsum(row[name] for row in rows) / total if scored == total else None
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.file.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        print(json.dumps(evaluate(data), allow_nan=False))
    except (OSError, ValueError, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
