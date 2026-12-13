"""Score one complete set of coverage-v2 labels locally. No calls or execution."""

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from statistics import median

DATA = Path(__file__).resolve().parents[1] / "assets" / "coverage-v2"


def archive(task=None, variants=False):
    for line in (DATA / "SHA256SUMS").read_text(encoding="utf8").splitlines():
        expected, name = line.split("  ")
        if hashlib.sha256((DATA / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"changed benchmark file: {name}")

    def load(name):
        return json.loads((DATA / name).read_text(encoding="utf8"))

    deck = load("deck.json")
    gold = {row["id"]: row["gold"] for row in load("gold.json")}
    if variants:
        anchors = set(load("protocol.json")["anchors"])
        deck = [row for row in deck if row["id"] in anchors] + load("variants.json")
    cases = {row["id"]: row for row in deck if not task or row["task"] == task}
    if not cases:
        raise ValueError("unknown task")
    return cases, gold


def evaluate(cases, gold, rows):
    seen, times, groups = set(), [], {}
    correct = wrong = review = invalid = 0
    for row in rows:
        key = row["id"]
        if None in row:
            raise ValueError("unexpected CSV column")
        if key not in cases or key in seen:
            raise ValueError("unexpected or duplicate id")
        seen.add(key)
        ms = float(row["ms"])
        flag = row["review"].lower()
        if not math.isfinite(ms) or ms < 0 or flag not in ("true", "false"):
            raise ValueError("invalid timing or review flag")
        times.append(ms)
        item = cases[key]
        parent = item.get("parent", key)
        label = row["label"]
        if item["kind"] == "multi":
            valid = len(label) == len(item["keys"]) and set(label) <= {"0", "1"}
        else:
            valid = label in item["keys"]
        match = valid and label == gold[parent]
        withheld = not valid or flag == "true" or label == "R"
        invalid += not valid
        correct += match
        review += withheld
        wrong += not withheld and not match
        groups.setdefault(parent, []).append(match)

    if seen != cases.keys():
        raise ValueError("incomplete case set")
    times.sort()
    result = dict(n=len(times), correct=correct, review=review, wrong=wrong, invalid=invalid,
                  p50_ms=round(median(times), 3), p95_ms=times[math.ceil(.95 * len(times)) - 1])
    if len(groups) != len(times):
        if any(len(g) != 3 for g in groups.values()):
            raise ValueError("incomplete variants")
        result.update(groups=len(groups), majority_correct=sum(sum(g) >= 2 for g in groups.values()),
                      all_correct=sum(all(g) for g in groups.values()))
    return result


def reference(cases, gold):
    models = {}
    with (DATA / "baseline.csv").open(encoding="utf8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["id"] in cases:
                models.setdefault(row["model"], []).append(row)
    return {name: evaluate(cases, gold, rows) for name, rows in models.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", help="one task from tasks-spec.json")
    parser.add_argument("--variants", action="store_true", help="score only the three-view groups")
    parser.add_argument("predictions", type=Path, nargs="?", help="CSV: id,label,review,ms")
    args = parser.parse_args()
    try:
        cases, gold = archive(args.task, args.variants)
        if args.predictions:
            with args.predictions.open(encoding="utf-8-sig", newline="") as stream:
                rows = csv.DictReader(stream, strict=True)
                if rows.fieldnames != ["id", "label", "review", "ms"]:
                    raise ValueError("expected id,label,review,ms")
                result = evaluate(cases, gold, rows)
        else:
            result = reference(cases, gold)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, csv.Error, TypeError, KeyError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
