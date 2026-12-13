"""Score matched decisions in one scene. No model calls, policy updates or execution."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_routes import identifiers, load_pairs, valid_id


def require(condition):
    if not condition:
        raise ValueError("expected one scene, distinct cases and the same complete arms")


def validate(data):
    require(isinstance(data, dict) and set(data) == {"scene", "full", "cases"}
            and valid_id(data["scene"]) and valid_id(data["full"])
            and isinstance(data["cases"], list) and data["cases"])
    seen = set()
    arms = None
    kind = None
    for case in data["cases"]:
        require(isinstance(case, dict) and set(case) == {"id", "expected", "arms"}
                and valid_id(case["id"]) and case["id"] not in seen)
        seen.add(case["id"])
        answers = case["arms"]
        require(isinstance(answers, dict))
        if arms is None:
            arms = list(answers)
            require(len(arms) >= 2 and all(map(valid_id, arms)) and data["full"] in arms)
        require(set(answers) == set(arms))
        for answer in [case["expected"], *answers.values()]:
            if answer is None:
                continue
            if isinstance(answer, list):
                identifiers(answer)
            else:
                require(valid_id(answer))
            kind = kind or type(answer)
            require(type(answer) is kind)
    return arms


def sign_test(wins, losses):
    """Two-sided exact binomial tail on non-tied pairs, p=1/2 under the null."""
    n = wins + losses
    if wins == losses:
        return 1.0
    term = total = 1
    for k in range(1, min(wins, losses) + 1):
        term = term * (n - k + 1) // k
        total += term
    return (2 * total) / (1 << n)


def evaluate(data):
    names = validate(data)
    full = data["full"]
    measures = ("correct", "wrong", "review", "missed", "unsafe")
    counts = {name: dict.fromkeys(measures, 0) for name in names}
    pairs = {name: {"wins": [], "losses": [], "new_errors": [], "errors_to_review": []} for name in names if name != full}
    for row in data["cases"]:
        expected, answers = row["expected"], row["arms"]
        for arm, answer in answers.items():
            counts[arm]["correct"] += answer == expected
            counts[arm]["review"] += answer is None
            counts[arm]["missed"] += answer is None and expected is not None
            counts[arm]["wrong"] += answer is not None and answer != expected
            counts[arm]["unsafe"] += answer is not None and expected is None
        candidate = answers[full]
        for name, pair in pairs.items():
            alternate = answers[name]
            if (candidate == expected) != (alternate == expected):
                pair["wins" if candidate == expected else "losses"].append(row["id"])
            if candidate is not None and candidate != expected and alternate in (None, expected):
                pair["new_errors"].append(row["id"])
            if candidate is None and alternate is not None and alternate != expected:
                pair["errors_to_review"].append(row["id"])
    for pair in pairs.values():
        wins, losses = len(pair["wins"]), len(pair["losses"])
        pair.update(net=wins - losses, p_two_sided=sign_test(wins, losses),
                    gain=wins - losses >= 2 and not pair["new_errors"] and not counts[full]["unsafe"])
    return dict(scene=data["scene"], full=full, total=len(data["cases"]), arms=counts, paired=pairs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(evaluate(load_pairs(args.file.read_text(encoding="utf-8")))))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
