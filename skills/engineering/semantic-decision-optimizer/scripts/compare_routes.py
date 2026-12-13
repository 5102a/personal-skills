"""Score independent, paired routing decisions. No network, execution or policy changes."""

import argparse
import json
from graphlib import TopologicalSorter
from pathlib import Path


def load_pairs(raw):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate JSON key")
        return result
    return json.loads(raw, object_pairs_hook=unique)


def valid_id(value):
    return isinstance(value, str) and value and value.strip() == value


def identifiers(values):
    if (not isinstance(values, list) or not all(map(valid_id, values))
            or len(set(values)) != len(values)):
        raise ValueError("expected a list of distinct nonempty identifiers")
    return set(values)


def check_criteria(row):
    required = identifiers(row["required"])
    forbidden = identifiers(row["forbidden"])
    if required & forbidden or not isinstance(row["before"], list):
        raise ValueError("conflicting or invalid criteria")
    graph = TopologicalSorter()
    for pair in row["before"]:
        if len(identifiers(pair)) != 2 or not set(pair) <= required:
            raise ValueError("each order constraint needs two required skills")
        graph.add(pair[1], pair[0])
    graph.prepare()  # Reject cyclic expectations before examining either answer.
    return required, forbidden


def score(route, required, forbidden, before, counts):
    if route is None:
        counts["review"] += 1
        return False
    used = identifiers(route)
    positions = {name: i for i, name in enumerate(route)}
    errors = {
        "missing": bool(required - used),
        "forbidden": bool(forbidden & used),
        "extra": bool(used - required - forbidden),
        "out_of_order": any(a in used and b in used and positions[a] > positions[b] for a, b in before),
    }
    for name, bad in errors.items():
        counts[name] += int(bad)
    correct = not any(errors.values())
    counts["correct"] += int(correct)
    return correct


def compare(data):
    if (not isinstance(data, dict) or set(data) != {"cases"}
            or not isinstance(data["cases"], list) or not data["cases"]):
        raise ValueError("expected nonempty cases")
    metrics = ("correct", "review", "missing", "forbidden", "extra", "out_of_order")
    arms = ("baseline", "candidate")
    totals = {arm: dict.fromkeys(metrics, 0) for arm in arms}
    wins, losses, seen = [], [], set()
    for row in data["cases"]:
        if (not isinstance(row, dict) or set(row) != {"id", "required", "forbidden", "before", *arms}
                or not valid_id(row["id"]) or row["id"] in seen):
            raise ValueError("invalid or duplicate case, or unpaired answers")
        seen.add(row["id"])
        required, forbidden = check_criteria(row)
        old, new = (score(row[arm], required, forbidden, row["before"], totals[arm]) for arm in arms)
        if old != new:
            (wins if new else losses).append(row["id"])
    return {"total": len(seen), **totals, "wins": wins, "losses": losses}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(compare(load_pairs(args.file.read_text(encoding="utf-8")))))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
