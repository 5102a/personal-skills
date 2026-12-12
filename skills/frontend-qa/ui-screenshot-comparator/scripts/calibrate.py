#!/usr/bin/env python3
"""Calibrate a versioned screenshot-comparison profile with a holdout gate."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import re
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if __name__ == "__main__":
    # NumPy and SciPy read these settings at import time. Leave host imports alone.
    from check_prerequisites import configure_cli_threads
    configure_cli_threads()

import numpy as np

from atomic_profile import AtomicProfile, load_atomic_profile
from comparison_core import (
    align_pair,
    combine_error,
    compute_feature_maps,
    defect_components,
    evaluate_maps,
    load_color,
    load_defect_mask,
    load_profile,
    load_valid_mask,
    merge_parameters,
)


SKILL_DIR = Path(__file__).resolve().parents[1]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--baseline-profile", type=Path)
    parser.add_argument("--min-improvement", type=float, default=0.005)
    parser.add_argument("--force", action="store_true")
    return parser.parse_args()


def resolve(base: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (base / path).resolve()


def load_cases(manifest_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    manifest_path = manifest_path.expanduser().resolve()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw_cases = manifest.get("cases", [])
    if len(raw_cases) < 4:
        raise ValueError("calibration_requires_at_least_4_cases")
    base = manifest_path.parent
    alignment_options = manifest.get("alignment", {})
    seen: set[str] = set()
    # Either side may be reused under a new filename or swapped across splits.
    origins: dict[tuple, tuple[str, str]] = {}
    grouped = any("source_group" in raw for raw in raw_cases)
    cases: list[dict[str, Any]] = []
    for raw in raw_cases:
        case_id = str(raw.get("id", ""))
        if not case_id or case_id in seen:
            raise ValueError(f"case_id_missing_or_duplicate: {case_id!r}")
        seen.add(case_id)
        split = raw.get("split")
        expected = raw.get("expected")
        if split not in {"train", "validation"}:
            raise ValueError(f"invalid_split: {case_id}: {split}")
        if expected not in {"pass", "fail"}:
            raise ValueError(f"invalid_expected: {case_id}: {expected}")
        reference_path = resolve(base, raw["reference"])
        actual_path = resolve(base, raw["actual"])
        reference = load_color(reference_path)
        actual = load_color(actual_path)
        keys = [("pixels", image.shape, hashlib.sha256(image).digest()) for image in (reference, actual)]
        if grouped:
            group = raw.get("source_group")
            if not isinstance(group, str) or not group.strip():
                raise ValueError(f"source_group_missing_or_invalid: {case_id}")
            keys.append(("source_group", group.strip()))
        for key in keys:
            prior_split, prior_case = origins.setdefault(key, (split, case_id))
            if prior_split != split:
                raise ValueError(f"calibration_split_leakage:{key[0]}: {prior_case}, {case_id}")
        masks = [resolve(base, value) for value in raw.get("masks", [])]
        reference_valid = load_valid_mask(masks, reference.shape[:2])
        aligned_reference, aligned_actual, alignment = align_pair(
            reference,
            actual,
            mode=str(alignment_options.get("mode", "auto")),
            max_shift=int(alignment_options.get("max_shift", 32)),
            min_overlap_ratio=float(alignment_options.get("min_overlap_ratio", 0.80)),
            min_alignment_score=float(alignment_options.get("min_alignment_score", 0.10)),
        )
        ref_x0, ref_y0, ref_x1, ref_y1 = alignment["reference_bounds"]
        valid = reference_valid[ref_y0:ref_y1, ref_x0:ref_x1]
        if not valid.any():
            raise ValueError(f"mask_excludes_aligned_pixels: {case_id}")
        expected_mask = None
        if raw.get("defect_mask"):
            reference_expected = load_defect_mask(
                resolve(base, raw["defect_mask"]),
                reference.shape[:2],
            )
            expected_mask = reference_expected[ref_y0:ref_y1, ref_x0:ref_x1] & valid
        cases.append({
            "id": case_id, "split": split, "expected": expected,
            "maps": compute_feature_maps(aligned_reference, aligned_actual),
            "valid": valid, "expected_mask": expected_mask,
            "alignment": alignment,
        })
    for split in ("train", "validation"):
        labels = {case["expected"] for case in cases if case["split"] == split}
        if labels != {"pass", "fail"}:
            raise ValueError(f"{split}_must_contain_pass_and_fail")
    return manifest, cases


def load_renderer_profile(manifest: dict[str, Any], manifest_path: Path) -> AtomicProfile:
    declared = manifest.get("renderer_profile")
    expected_keys = {"path", "schema_version", "profile_name"}
    if not isinstance(declared, dict) or set(declared) != expected_keys:
        raise ValueError("renderer_profile_identity_invalid")
    profile_path = resolve(manifest_path.parent, declared["path"])
    try:
        payload = json.loads(profile_path.read_text(encoding="utf-8"))
        pair = payload["renderer_pair"]
        reference_renderer, actual_renderer = pair["reference"], pair["actual"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as error:
        raise ValueError(f"renderer_profile_read_failed:{error}") from error
    profile = load_atomic_profile(profile_path, reference_renderer, actual_renderer, SKILL_DIR)
    actual_identity = {"schema_version": profile.payload["schema_version"], "profile_name": profile.payload["profile_name"]}
    declared_identity = {"schema_version": declared["schema_version"], "profile_name": declared["profile_name"]}
    if declared_identity != actual_identity:
        raise ValueError(f"renderer_profile_identity_mismatch:declared={declared_identity}:actual={actual_identity}")
    return profile


def mask_f1(predicted: np.ndarray, expected: np.ndarray, valid: np.ndarray) -> float:
    predicted = predicted & valid
    expected = expected & valid
    true_positive = int((predicted & expected).sum())
    false_positive = int((predicted & ~expected & valid).sum())
    false_negative = int((~predicted & expected & valid).sum())
    denominator = 2 * true_positive + false_positive + false_negative
    return 1.0 if denominator == 0 else (2.0 * true_positive) / denominator


def evaluate(parameters: dict[str, Any], cases: list[dict[str, Any]], split: str) -> dict[str, Any]:
    selected = [case for case in cases if case["split"] == split]
    scores = []
    for case in selected:
        result = evaluate_maps(case["maps"], case["valid"], parameters)
        expected = case["expected_mask"]
        f1 = None if expected is None else mask_f1(result["defect_mask"], expected, case["valid"])
        scores.append((result["changed_pixel_ratio"], f1))
    return _summarize(parameters, selected, scores)


def _summarize(parameters: dict[str, Any], selected: list[dict[str, Any]],
               scores: list[tuple[float, float | None]]) -> dict[str, Any]:
    recalls: dict[str, list[bool]] = {"pass": [], "fail": []}
    localization_scores: list[float] = []
    pass_changed_ratios: list[float] = []
    details = []
    for case, (ratio, f1) in zip(selected, scores, strict=True):
        predicted = "fail" if ratio >= float(parameters["failure_changed_pixel_ratio"]) else "pass"
        correct = predicted == case["expected"]
        recalls[case["expected"]].append(correct)
        if case["expected"] == "pass":
            pass_changed_ratios.append(ratio)
        if f1 is not None:
            localization_scores.append(f1)
        details.append({
            "id": case["id"], "expected": case["expected"], "predicted": predicted,
            "changed_pixel_ratio": round(ratio, 6), "correct": correct,
            "alignment": case["alignment"],
        })
    balanced_accuracy = float(np.mean([
        np.mean(values) for values in recalls.values() if values
    ]))
    localization_f1 = float(np.mean(localization_scores)) if localization_scores else None
    objective = balanced_accuracy if localization_f1 is None else 0.6 * balanced_accuracy + 0.4 * localization_f1
    return {
        "objective": round(objective, 6),
        "balanced_accuracy": round(balanced_accuracy, 6),
        "localization_f1": round(localization_f1, 6) if localization_f1 is not None else None,
        "mean_pass_changed_pixel_ratio": round(float(np.mean(pass_changed_ratios)), 6),
        "case_count": len(selected), "cases": details,
    }


def candidate_parameters(baseline: dict[str, Any]):
    weight_options = [
        baseline["weights"],
        {"structure": 0.70, "color": 0.20, "edge": 0.10},
        {"structure": 0.55, "color": 0.30, "edge": 0.15},
        {"structure": 0.45, "color": 0.40, "edge": 0.15},
        {"structure": 0.50, "color": 0.20, "edge": 0.30},
    ]
    thresholds = sorted({float(baseline["combined_error_threshold"]), 0.06, 0.08, 0.10, 0.12, 0.15})
    minimum_pixels = sorted({int(baseline["min_defect_pixels"]), 10, 20, 40})
    failure_ratios = sorted({float(baseline["failure_changed_pixel_ratio"]), 0.0005, 0.001, 0.002, 0.005})
    seen: set[str] = set()
    for weights, threshold, min_pixels, failure_ratio in itertools.product(
        weight_options, thresholds, minimum_pixels, failure_ratios
    ):
        candidate = deepcopy(baseline)
        candidate.update({
            "weights": weights,
            "combined_error_threshold": threshold,
            "min_defect_pixels": min_pixels,
            "failure_changed_pixel_ratio": failure_ratio,
        })
        candidate = merge_parameters(candidate)
        key = json.dumps(candidate, sort_keys=True)
        if key not in seen:
            seen.add(key)
            yield candidate


def _case_scores(case: dict[str, Any], batch: list[dict[str, Any]]) -> dict[tuple, tuple[float, float | None]]:
    """One weight combination, one label image per threshold, only scalar results retained."""
    valid = case["valid"]
    valid_count = int(valid.sum())
    expected = case["expected_mask"]
    if expected is not None:
        expected = expected & valid
        expected_count = int(expected.sum())
    combined = combine_error(case["maps"], batch[0])
    scores = {}
    for threshold, candidates in itertools.groupby(batch, key=lambda p: p["combined_error_threshold"]):
        raw = (combined >= float(threshold)) & valid
        count, labels, _ = defect_components(raw)
        areas = np.bincount(labels[raw], minlength=count)
        areas[0] = 0  # Background is never selected by filter_defect_mask.
        if expected is not None:
            hits = np.bincount(labels[raw & expected], minlength=count)
        for minimum in dict.fromkeys(int(p["min_defect_pixels"]) for p in candidates):
            keep = areas >= minimum
            changed = int(areas[keep].sum())
            f1 = None
            if expected is not None:
                denominator = changed + expected_count
                f1 = 2.0 * int(hits[keep].sum()) / denominator if denominator else 1.0
            scores[threshold, minimum] = (changed / valid_count, f1)
        del labels
    return scores


def evaluate_candidates(baseline: dict[str, Any], cases: list[dict[str, Any]]):
    """Preserve product order: ties must favor the first candidate."""
    selected = [case for case in cases if case["split"] == "train"]
    for _, group in itertools.groupby(candidate_parameters(baseline), key=lambda p: p["weights"]):
        batch = list(group)
        tables = [_case_scores(case, batch) for case in selected]
        for candidate in batch:
            key = candidate["combined_error_threshold"], int(candidate["min_defect_pixels"])
            yield candidate, _summarize(candidate, selected, [table[key] for table in tables])


def main() -> int:
    args = parse_args()
    manifest_path = args.manifest.expanduser().resolve()
    manifest, cases = load_cases(manifest_path)
    renderer_profile = load_renderer_profile(manifest, manifest_path)
    baseline, _ = load_profile(args.baseline_profile) if args.baseline_profile else (deepcopy(renderer_profile.legacy_parameters), None)
    baseline_train = evaluate(baseline, cases, "train")
    baseline_validation = evaluate(baseline, cases, "validation")

    best_parameters = baseline
    best_train = baseline_train
    candidate_count = 0
    for candidate, metrics in evaluate_candidates(baseline, cases):
        candidate_count += 1
        rank = (metrics["objective"], -metrics["mean_pass_changed_pixel_ratio"])
        best_rank = (best_train["objective"], -best_train["mean_pass_changed_pixel_ratio"])
        if rank > best_rank:
            best_parameters, best_train = candidate, metrics

    selected_validation = evaluate(best_parameters, cases, "validation")
    improvement = selected_validation["objective"] - baseline_validation["objective"]
    accepted = improvement >= args.min_improvement
    output = args.output_dir.expanduser().resolve(strict=False)
    report_path = output / "calibration-report.json"
    if report_path.exists() and not args.force:
        raise FileExistsError("calibration-report.json exists; pass --force only after approval")
    output.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    timestamp = now.strftime("%Y%m%dT%H%M%SZ")
    safe_name = re.sub(r"[^a-zA-Z0-9_.-]+", "-", str(manifest.get("profile_name", "ui-compare"))).strip("-") or "ui-compare"
    profile_path = output / f"{safe_name}-{timestamp}.json"
    profile_payload = None
    if accepted:
        profile_payload = {
            "schema_version": 1,
            "name": safe_name,
            "created_at": now.isoformat(),
            "parent_profile": str(args.baseline_profile.expanduser().resolve()) if args.baseline_profile else str(renderer_profile.path),
            "parameters": best_parameters,
            "calibration": {
                "manifest": str(manifest_path), "candidate_count": candidate_count,
                "min_improvement": args.min_improvement, "validation_improvement": round(improvement, 6),
                "train_metrics": best_train, "validation_metrics": selected_validation,
            },
        }
        profile_path.write_text(json.dumps(profile_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    report = {
        "status": "complete", "accepted": accepted,
        "manifest": str(manifest_path), "baseline_profile": str(args.baseline_profile.expanduser().resolve()) if args.baseline_profile else str(renderer_profile.path),
        "base_profile_identity": {
            "profile_name": renderer_profile.payload["profile_name"],
            "schema_version": renderer_profile.payload["schema_version"],
            "path": str(renderer_profile.path), "sha256": renderer_profile.sha256,
        },
        "candidate_count": candidate_count, "min_improvement": args.min_improvement,
        "validation_improvement": round(improvement, 6),
        "baseline": {"parameters": baseline, "train": baseline_train, "validation": baseline_validation},
        "selected": {"parameters": best_parameters, "train": best_train, "validation": selected_validation},
        "profile_path": str(profile_path) if accepted else None,
        "rejection_reason": None if accepted else "validation improvement did not reach the acceptance gate",
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
