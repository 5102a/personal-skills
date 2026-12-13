"""Suggest a bounded offline pilot from trusted task metadata. Never call a model."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from route import text, unique_object


DEFAULTS = {"binary": "S01", "exclusive": "S02", "multi": "S03",
            "progress": "S04", "ranking": "S09"}
LIMITS = {"exclusive": 12, "multi": 6, "ranking": 8}
STEPS = {
    "S01": ("decide_yes_no",),
    "S02": ("responsibilities_with_other", "choose_one", "review_if_other"),
    "S03": ("route.step(spec, first_only=True)", "check_dependencies_and_order", "preview_only"),
    "S04": ("decision_batch(progress, noise, blocked)", "review_if_blocked", "check_conflicts"),
    "S05": ("views.decide(spec)", "check_review_before_majority"),
    "S06": ("decide_yes_no", "check_new_counterfactual_once", "review_if_inconsistent"),
    "S09": ("shared_levels", "score_levels", "stable_sort_keep_ties"),
}
FLAGS = {"explicit", "auto_allowed", "deterministic", "high_risk", "external_allowed"}


def validate(request):
    required = FLAGS | {"scene", "shape", "evidence", "review"}
    if (not isinstance(request, dict) or not required <= request.keys()
            or request.keys() - required - {"count", "validated", "collections",
                                         "downstream", "trials", "allowed_failures"}
            or any(type(request[key]) is not bool for key in FLAGS)
            or not text(request["scene"]) or request["scene"].strip() != request["scene"]
            or not text(request["shape"]) or request["shape"] not in DEFAULTS
            or request["evidence"] not in ("ready", "conflict", "missing")
            or request["review"] not in ("none", "complaint", "blocked", "low_confidence", "other")):
        raise ValueError("invalid task metadata or missing safeguards")
    if "collections" in request and (type(request["collections"]) is not int or request["collections"] < 0):
        raise ValueError("expected a nonnegative collection count")
    if request["shape"] in LIMITS:
        if type(request.get("count")) is not int:
            raise ValueError("expected an integer count")
    elif "count" in request:
        raise ValueError("unexpected count")


def local(reason, action="original_review"):
    return dict(status="local", reason=reason, strategy=None, steps=[action],
                max_calls=0, fallback="original_review")


def evaluation(request):
    """The trial target is offline and never grants additional runtime calls."""
    use = request.get("downstream")
    if "downstream" not in request:
        if "trials" in request or "allowed_failures" in request:
            raise ValueError("specify the downstream use")
        if not request["high_risk"]:
            return None  # Legacy plans have no measured acceptance target.
        use = "gate"
    k = request.get("trials", 3)
    if type(k) is not int or k < 1 or use not in ("verified_search", "advisory", "gate"):
        raise ValueError("invalid downstream use or trial count")
    if "allowed_failures" in request and use != "advisory":
        raise ValueError("only advisory use accepts a failure allowance")
    allowed = request.get("allowed_failures", (k - 1) // 2)
    if type(allowed) is not int or not 0 <= allowed < k:
        raise ValueError("invalid failure allowance")
    if request["high_risk"] or request.get("allowed_failures") == 0:
        use = "gate"
    required = {"verified_search": 1, "advisory": k - allowed, "gate": k}[use]
    return dict(downstream=use, k=k, minimum=required,
                unit="local_check" if use == "gate" else "distinct_variant",
                metric={"verified_search": "pass@k", "advisory": "at_least_m", "gate": "pass^k"}[use])


def plan(request):
    validate(request)
    target = evaluation(request)
    result = _select(request, target)
    if target:
        result["evaluation"] = target
        if result["status"] == "pilot":
            action = "independent_verification" if target["downstream"] == "verified_search" else "review_candidates"
            result["steps"] = [*result["steps"], action]
    return result


def _select(request, target):
    if request["high_risk"]:
        return local("high_risk", "human_review")
    if target and target["downstream"] == "gate":
        return local("strict_gate", "authoritative_check_and_independent_review")
    if request["review"] != "none":
        return local(request["review"])
    if request["explicit"] or not request["auto_allowed"]:
        return local("fixed_scope", "respect_original_scope")
    if request["evidence"] != "ready":
        if request["evidence"] == "missing" and request.get("collections") == 0:
            return local("missing", "collect_once")
        return local(request["evidence"])
    if request["deterministic"]:
        return local("deterministic", "program")
    if not request["external_allowed"]:
        return local("no_disclosure")
    shape = request["shape"]
    if shape in LIMITS and not 2 <= request["count"] <= LIMITS[shape]:
        return local("out_of_range")
    strategy = DEFAULTS[shape]
    calls = request["count"] if shape == "ranking" else 1
    reason = "shape"
    if "validated" in request:
        choice = request["validated"]
        if (not isinstance(choice, dict) or choice.keys() != {"scene", "shape", "strategy"}
                or choice["scene"] != request["scene"] or choice["shape"] != shape
                or choice["strategy"] != strategy
                and not (shape == "binary" and choice["strategy"] in ("S05", "S06"))):
            raise ValueError("unsupported or mismatched strategy selection")
        strategy = choice["strategy"]
        calls = {"S05": 3, "S06": 2}.get(strategy, calls)
        reason = "validated"
    return dict(status="pilot", reason=reason, strategy=strategy, steps=list(STEPS[strategy]),
                max_calls=calls, fallback="original_review")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    args = parser.parse_args()
    try:
        request = json.loads(args.spec.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        print(json.dumps(plan(request)))
    except (OSError, ValueError, OverflowError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
