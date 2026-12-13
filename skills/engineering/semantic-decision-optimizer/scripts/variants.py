"""Prepare distinct closed-set questions and align choose_one receipts offline."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
from route import text, unique_object
from shortlist import classify, labels


def normalized(value):
    if not text(value):
        raise ValueError("expected nonempty text")
    key = "".join(c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum())
    if not key:
        raise ValueError("empty after normalization")
    return key


def prepare(spec):
    """Keep the facts fixed. A reviewer must still check semantic equivalence."""
    if (not isinstance(spec, dict) or set(spec) != {"claim", "state", "views"}
            or not text(spec["claim"]) or not text(spec["state"])
            or not isinstance(spec["views"], list) or len(spec["views"]) < 2):
        raise ValueError("expected a fixed claim, state and at least two views")
    angles, questions, menus = set(), set(), set()
    bindings, requests = {}, []
    keys = None
    for view in spec["views"]:
        if (not isinstance(view, dict) or set(view) != {"angle", "question", "options"}
                or not isinstance(view["options"], list)
                or not all(isinstance(pair, list) and len(pair) == 2 for pair in view["options"])):
            raise ValueError("expected angle, question and ordered [id, label] pairs")
        ids = [pair[0] for pair in view["options"]]
        options = [pair[1] for pair in view["options"]]
        menu = tuple(map(normalized, options))
        if (not labels(ids) or not labels(options) or len(set(menu)) != len(menu)
                or (keys is not None and set(ids) != keys)):
            raise ValueError("inconsistent or ambiguous options")
        keys = set(ids)
        for key, label in zip(ids, menu, strict=True):
            if bindings.setdefault(label, key) != key:
                raise ValueError("option changed meaning")
        for seen, value in ((angles, normalized(view["angle"])),
                            (questions, normalized(view["question"])), (menus, menu)):
            if value in seen:
                raise ValueError("vary angle, question and option wording or order")
            seen.add(value)
        requests.append(dict(state=spec["state"], question=view["question"], options=options))
    return requests


def tally(spec, records):
    """Count only clear votes, keeping the full aligned distributions for review."""
    requests = prepare(spec)
    if not isinstance(records, list) or len(records) != len(requests):
        raise ValueError("expected one receipt per view")
    models, votes, rankings = set(), [], []
    seen = set()
    for view, args, record in zip(spec["views"], requests, records, strict=True):
        if (not isinstance(record, dict) or record.get("args") != args
                or record.get("tool") != "choose_one" or record.get("error") is not False
                or not isinstance(record.get("response"), dict)):
            raise ValueError("mismatched or failed receipt")
        key = record.get("receipt_id")
        if not text(key) or key != key.strip() or key in seen:
            raise ValueError("missing or reused receipt id")
        seen.add(key)
        reply = record["response"]
        result = classify(reply, args["options"], 2, None)
        models.add(reply.get("structuredContent", reply)["model"])
        ids = {label: key for key, label in view["options"]}
        ranked = [dict(item, label=ids[item["label"]]) for item in result["ranked"]]
        rankings.append(ranked)
        votes.append(ranked[0]["label"] if result["status"] == "preview" else None)
    if len(models) != 1:
        raise ValueError("mixed models")
    majority = next((key for key, n in Counter(votes).items()
                     if key is not None and 2 * n > len(votes)), None)
    return dict(votes=votes, rankings=rankings, majority=majority,
                review=majority is None or any(v != majority for v in votes))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("receipts", type=Path, nargs="?")
    args = parser.parse_args()

    def load(path):
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)

    try:
        spec = load(args.spec)
        result = tally(spec, load(args.receipts)) if args.receipts else prepare(spec)
        print(json.dumps(result, allow_nan=False))
    except (ValueError, OSError, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
