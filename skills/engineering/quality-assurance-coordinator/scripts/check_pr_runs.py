#!/usr/bin/env python3
"""离线复盘 PR 检查回执，不判断是否可合入。"""

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
from statistics import median
import sys


ACTIVE = ("required", "advisory")
RESULTS = {
    "business": ("success", "failure"),
    "review": ("clear", "findings", "pending"),
}
COMMON = ("error", "cancelled", "running", "unknown", "skipped")


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("JSON 键重复")
    return obj


def identifier(value):
    placeholders = ("unknown", "null", "none", "n/a", "na", "tbd", "pending", "未知", "未验证", "?", "-")
    return (isinstance(value, str) and bool(value) and value.isprintable()
            and value.strip() == value and value.casefold() not in placeholders)


def timestamp(value):
    if value is None:
        return None
    pattern = r"[0-9]{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-](?:(?:0\d|1[0-3]):[0-5]\d|14:00))"
    if not isinstance(value, str) or value.endswith("-00:00") or not re.fullmatch(pattern, value, re.ASCII):
        raise ValueError("请提供含时区的完整时间")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def validate(row):
    allowed = {"pr", "head", "version", "mode", "business", "review", "merged"}
    if not isinstance(row, dict) or row.keys() - allowed:
        raise ValueError("样本结构不符")
    if not identifier(row.get("pr")) or not identifier(row.get("head")):
        raise ValueError("需要 pr 和 head")
    if row.get("mode") not in ACTIVE + ("paused", "unknown"):
        raise ValueError("检查模式不明请填 unknown")
    if row.get("version") is not None and not identifier(row["version"]):
        raise ValueError("组合标识无效")
    for kind, results in RESULTS.items():
        run = row.get(kind)
        if run is None:
            continue
        counts = ("retries", "cost_nanousd") if kind == "review" else ()
        if not isinstance(run, dict) or run.keys() - {"head", "version", "result", "finished", *counts}:
            raise ValueError(f"{kind} 结构不符")
        if run.get("result") not in results + COMMON:
            raise ValueError(f"{kind} 缺少已知结果类型")
        if run["result"] == "running" and run.get("finished") is not None:
            raise ValueError("未完工不能给出完成时间")
        for key in ("head", "version"):
            if run.get(key) is not None and not identifier(run[key]):
                raise ValueError(f"{kind} 的 {key} 无效")
        for key in counts:
            value = run.get(key)
            if value is not None and not (type(value) is int and 0 <= value < 2**53):
                raise ValueError(f"{key} 须为非负安全整数")


def match(row, run):
    if not run.get("head"):
        return "unknown"
    if run["head"] != row["head"]:
        return "stale"
    if not row.get("version"):
        return "head_only"
    if not run.get("version"):
        return "unknown"
    return "exact" if run["version"] == row["version"] else "stale"


def measure(row):
    business = row.get("business") or {}
    review = row.get("review") or {}
    b_match, r_match = match(row, business), match(row, review)
    b_result, r_result = business.get("result", "unknown"), review.get("result", "unknown")
    end = timestamp(business.get("finished"))
    reviewed = timestamp(review.get("finished"))
    merged = timestamp(row.get("merged"))

    active = row["mode"] in ACTIVE
    have_business = b_match in ("exact", "head_only") and b_result == "success"
    have_review = active and r_match in ("exact", "head_only")
    # 旧记录可能只有候选版本。允许描述并行时间差，不能据此认定评审有效。
    versions = {item.get("version") for item in (row, review, business)} - {None}
    wait = after = None
    if have_business and end:
        if have_review and reviewed and len(versions) <= 1:
            wait = max(0, (reviewed - end).total_seconds())
        if merged and merged >= end:
            after = (merged - end).total_seconds()
    return {
        "pr": row["pr"], "head": row["head"], "version": row.get("version"), "mode": row["mode"],
        "business": b_result, "business_match": b_match,
        "review": r_result, "review_match": r_match,
        "effective": active and r_match == "exact" and r_result in ("clear", "findings"),
        "extra_wait_seconds": wait, "business_to_merge_seconds": after,
        "retries": review.get("retries") if have_review else None,
        "cost_nanousd": review.get("cost_nanousd") if have_review else None,
    }


def analyze(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("需要非空样本数组")
    seen = {}
    measured = []
    for index, row in enumerate(rows, 1):
        try:
            validate(row)
            versions = seen.setdefault((row["pr"], row["head"]), set())
            version = row.get("version")
            if version in versions or None in versions or (versions and version is None):
                raise ValueError("重复或无法区分的样本，请先核对重跑记录")
            versions.add(version)
            measured.append(measure(row))
        except ValueError as error:
            raise ValueError(f"第 {index} 条记录：{error}") from error
    active = sum(row["mode"] in ACTIVE for row in measured)
    report = {"samples": len(rows), "active": active, "effective": sum(row["effective"] for row in measured)}
    for field in ("extra_wait_seconds", "business_to_merge_seconds", "retries", "cost_nanousd"):
        values = [row[field] for row in measured if row[field] is not None]
        summary = {"known": len(values), "missing": len(rows) - len(values),
                   "median": median(values) if values else None, "max": max(values, default=None)}
        if field in ("retries", "cost_nanousd"):
            summary["total"] = sum(values) if values else None
        report[field] = summary
    report["rows"] = measured
    return report


def read_stdin():
    # Piped JSON is UTF-8 even if the host uses a different console code page.
    if hasattr(sys.stdin, "buffer"):
        return sys.stdin.buffer.read().decode("utf-8")
    return sys.stdin.read()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", help="脱敏 JSON 数组，- 从标准输入读取")
    args = parser.parse_args()
    try:
        raw = read_stdin() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
        print(json.dumps(analyze(json.loads(raw, object_pairs_hook=unique_keys))))
    except (OSError, ValueError, RecursionError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
