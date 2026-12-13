"""Offline three-view majority for one fixed claim. Never calls a model or acts."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from route import first_wave, number, text, unique_object


def require(condition):
    if not condition:
        raise ValueError("invalid view specification or receipt")


def prepare(spec):
    require(isinstance(spec, dict) and set(spec) == {"claim", "state", "views"}
            and text(spec["claim"]) and text(spec["state"]))
    views = spec["views"]
    require(isinstance(views, list) and len(views) == 3)
    raw = json.dumps(["views-v1", spec], ensure_ascii=False, sort_keys=True)
    token = hashlib.sha256(raw.encode()).hexdigest()[:20]
    items, groups, prompts = [], [], set()
    for index, view in enumerate(views):
        require(isinstance(view, dict))
        fields = set(view) - {"evidence"}
        if index < 2:
            require(fields == {"proposition", "invert"} and view["invert"] is bool(index))
            prompt = view["proposition"]
            question = {"id": "vote", "proposition": prompt}
        else:
            labels = ["no", "unknown", "yes"]
            require(fields == {"question", "order", *labels} and isinstance(view["order"], list)
                    and all(map(text, view["order"])) and sorted(view["order"]) == labels
                    and all(text(view[k]) for k in labels)
                    and len({view[k].strip().casefold() for k in labels}) == 3)
            prompt = view["question"]
            question = {"id": "vote", "question": prompt, "options": [view[k] for k in view["order"]]}
        require(text(prompt))
        prompts.add(prompt.strip().casefold())
        evidence = view.get("evidence", {"source": "shared", "text": spec["state"]})
        require(isinstance(evidence, dict) and set(evidence) == {"source", "text"}
                and text(evidence["text"]) and text(evidence["source"]))
        # Merge overlapping sources transitively. Even distinct groups may be correlated.
        group = {("id", evidence["source"].strip()), ("text", " ".join(evidence["text"].split()))}
        for other in groups.copy():
            if group & other:
                group.update(other)
                groups.remove(other)
        groups.append(group)
        items.append({"id": f"v{index}_{token}", "state": evidence["text"], "questions": [question]})
    require(len(prompts) == 3)
    return {"items": items, "parallelism": 3}, len(groups)


def normalize(view, result):
    confidence = result.get("confidence")
    if result.get("needs_review") is not False or not number(confidence) or not .8 <= confidence <= 1:
        return None, True
    if "invert" in view:
        p = result.get("p_yes")
        require(number(p) and p <= 1 and p != .5 and result.get("answer") is (p > .5)
                and math.isclose(confidence, max(p, 1-p)))
        return result["answer"] != view["invert"], False
    choice = result.get("choice")
    options = {view["yes"]: True, view["no"]: False, view["unknown"]: None}
    require(text(choice) and choice in options)
    if "probabilities" in result:
        probs = result["probabilities"]
        require(isinstance(probs, dict) and probs.keys() == options.keys()
                and all(number(p) and p <= 1 for p in probs.values())
                and abs(sum(probs.values())-1) <= .03
                and all(probs[choice] > p for k, p in probs.items() if k != choice))
        # A separate confidence field must not make a near-tie decisive.
        if probs[choice] < .8:
            return None, True
    return options[choice], False


def tally(spec, args, reply):
    require(isinstance(reply, dict) and reply.get("isError", False) is False)
    batch = reply.get("structuredContent", reply)
    require(isinstance(batch, dict) and type(batch.get("calls")) is int and batch["calls"] == 3
            and isinstance(batch.get("items"), list) and len(batch["items"]) == 3
            and number(batch.get("elapsed_ms")) and number(batch.get("cost_usd"))
            and number(batch.get("known_cost_usd")))
    items = {item["id"]: item for item in batch["items"]}
    review = batch.get("needs_review") is not False
    votes, models, confidences, costs = [], set(), [], []
    for view, request in zip(spec["views"], args["items"], strict=True):
        item = items[request["id"]]
        require(isinstance(item["receipts"], list) and isinstance(item["results"], list))
        receipt, = item["receipts"]
        result, = item["results"]
        require(isinstance(receipt, dict) and first_wave(receipt) and receipt.get("status") == "ok"
                and receipt.get("http_status", 200) == 200 and number(receipt.get("cost_usd"))
                and number(receipt.get("elapsed_ms")) and isinstance(result, dict)
                and first_wave(result) and result.get("id") == "vote" and result.get("status") == "ok"
                and text(result.get("model")))
        costs.append(receipt["cost_usd"])
        models.add(result["model"])
        vote, weak = normalize(view, result)
        if item.get("status") != "ok" or item.get("advice") != "assist" or item.get("needs_review") is not False:
            vote, weak = None, True
        review |= weak
        votes.append(vote)
        if vote is not None:
            confidences.append(result["confidence"])
    require(len(models) == 1 and batch["known_cost_usd"] == batch["cost_usd"]
            and math.isclose(sum(costs), batch["cost_usd"], rel_tol=1e-12))
    count = max(votes.count(True), votes.count(False))
    answer = votes.count(True) >= 2 if count >= 2 else None
    return {"status": "review" if review or answer is None else "majority",
            "answer": answer, "votes": votes, "agreement": count / 3,
            "min_confidence": min(confidences) if len(confidences) == 3 else None}


def decide(spec, *replies):
    args, groups = prepare(spec)
    if not replies:
        return {"status": "ask", "arguments": args, "evidence_groups": groups}
    try:
        reply, = replies
        result = tally(spec, args, reply)
    except (ValueError, TypeError, KeyError, OverflowError):
        result = {"status": "review", "reason": "invalid_receipt_check_usage",
                  "answer": None, "votes": [None] * 3, "agreement": 0, "min_confidence": None}
    return {**result, "evidence_groups": groups}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("reply", type=Path, nargs="?")
    args = parser.parse_args()
    try:
        inputs = [json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
                  for path in (args.spec, args.reply) if path is not None]
        print(json.dumps(decide(*inputs), ensure_ascii=False))
    except (OSError, ValueError, OverflowError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
