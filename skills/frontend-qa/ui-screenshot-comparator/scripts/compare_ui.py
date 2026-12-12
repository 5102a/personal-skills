#!/usr/bin/env python3
"""Compare two UI screenshots with pragmatic atomic-style acceptance."""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

if __name__ == "__main__":
    # NumPy and SciPy read these settings at import time. Leave host imports alone.
    from check_prerequisites import configure_cli_threads
    configure_cli_threads()

import cv2
import numpy as np

from atomic_acceptance import build_failure_report, evaluate_atomic
from atomic_capture import project_metadata, route_capture
from atomic_color import color_capture_audit, inspect_color_context
from atomic_entities import EntityLimitExceeded
from atomic_profile import ProfileError, apply_legacy_calibration, load_atomic_profile, resolve_builtin_profile
from atomic_reporting import build_cli_summary, build_complete_report, write_atomic_files
from atomic_scale import scale_consistency_gate
from comparison_core import align_pair, load_color, load_profile, load_valid_mask
from legacy_evidence import build_legacy_evidence, write_legacy_files
from metadata_loader import load_optional_metadata
from responsive_checks import analyze_responsive, write_responsive_files


OUTPUT_NAMES = {
    "report.json", "report.md", "comparison.png", "comparison-components.png", "alignment-overlay.png", "difference-only.png",
    "responsive-report.json", "responsive-report.md", "responsive-comparison.png",
    "legacy-report.json", "legacy-report.md", "legacy-heatmap.png", "legacy-defect-mask.png",
    "heatmap.png", "defect-mask.png",
    "side-by-side.png", "aligned-reference.png", "aligned-actual.png",
    # Guard outputs from pre-80/20 versions as well.
    "atomic-report.json", "atomic-report.md", "atomic-comparison.png",
}


class RuntimeArgsError(ValueError):
    pass


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("positional_reference", nargs="?", type=Path, metavar="REFERENCE")
    parser.add_argument("positional_actual", nargs="?", type=Path, metavar="ACTUAL")
    parser.add_argument("-o", "--output", type=Path, default=Path("ui-diff-result"))
    parser.add_argument("--pair", choices=("web-web", "figma-web"))
    parser.add_argument("--summary", action="store_true", help="print a compact atomic receipt and keep the full report on disk")
    parser.add_argument("--legacy", action="store_true", help="run the legacy pixel comparator instead of atomic acceptance")
    parser.add_argument("--legacy-evidence", action="store_true", help="add prefixed legacy heatmap/localization evidence")
    parser.add_argument("--debug-artifacts", action="store_true", help="write aligned and side-by-side diagnostic images")
    parser.add_argument("--mask", type=Path, action="append", default=[])
    parser.add_argument("--figma-metadata", type=Path)
    parser.add_argument("--dom-metadata", type=Path)
    parser.add_argument("--responsive-actual", type=Path, action="append", default=[], help="additional Web screenshots at distinct viewport sizes")
    parser.add_argument("--force", action="store_true")

    hidden = argparse.SUPPRESS
    parser.add_argument("--reference", type=Path, help=hidden)
    parser.add_argument("--actual", type=Path, help=hidden)
    parser.add_argument("--atomic", action="store_true", help=hidden)
    parser.add_argument("--renderer-profile", type=Path, help=hidden)
    parser.add_argument("--reference-renderer", choices=("web", "figma"), help=hidden)
    parser.add_argument("--actual-renderer", choices=("web", "figma"), help=hidden)
    parser.add_argument("--profile", type=Path, help=hidden)
    parser.add_argument("--legacy-calibration-profile", type=Path, help=hidden)
    parser.add_argument("--legacy-calibration-report", type=Path, help=hidden)
    parser.add_argument("--alignment-mode", choices=("auto", "strict"), default="auto", help=hidden)
    parser.add_argument("--max-shift", type=int, default=32, help=hidden)
    parser.add_argument("--min-overlap-ratio", type=float, default=.80, help=hidden)
    parser.add_argument("--min-alignment-score", type=float, default=.10, help=hidden)
    return parser.parse_args()


def _normalize_args(args: argparse.Namespace) -> argparse.Namespace:
    positional_used = args.positional_reference is not None or args.positional_actual is not None
    flags_used = args.reference is not None or args.actual is not None
    if positional_used and flags_used:
        raise RuntimeArgsError("positional_and_legacy_input_flags_conflict")
    if positional_used:
        args.reference, args.actual = args.positional_reference, args.positional_actual
    if args.summary and args.legacy:
        raise RuntimeArgsError("summary_is_only_for_atomic_mode")
    if args.atomic and args.legacy:
        raise RuntimeArgsError("atomic_and_legacy_modes_conflict")
    if args.legacy and args.legacy_evidence:
        raise RuntimeArgsError("legacy_evidence_is_only_for_atomic_mode")

    explicit_pair = tuple(args.pair.split("-")) if args.pair else None
    explicit_renderers = (args.reference_renderer, args.actual_renderer)
    if any(explicit_renderers) and not all(explicit_renderers):
        raise RuntimeArgsError("both_legacy_renderer_flags_are_required")
    if explicit_pair and all(explicit_renderers) and explicit_pair != explicit_renderers:
        raise RuntimeArgsError("pair_and_legacy_renderer_flags_conflict")
    if explicit_pair:
        args.reference_renderer, args.actual_renderer = explicit_pair
    elif not all(explicit_renderers):
        args.reference_renderer, args.actual_renderer = "web", "web"

    atomic_only = (
        args.pair, *explicit_renderers, args.renderer_profile, args.figma_metadata, args.dom_metadata, args.responsive_actual,
        args.legacy_calibration_profile, args.legacy_calibration_report,
    )
    if args.legacy and any(atomic_only):
        raise RuntimeArgsError("legacy_mode_conflicts_with_atomic_options")
    return args


def ensure_output(output: Path, force: bool) -> Path:
    resolved = output.expanduser().resolve(strict=False)
    existing = sorted(
        (resolved / name for name in OUTPUT_NAMES if (resolved / name).is_symlink() or (resolved / name).exists()),
        key=lambda path: path.name,
    )
    if existing and not force:
        raise FileExistsError(f"output_files_exist: {', '.join(path.name for path in existing)}; pass --force only after approval")
    if force:
        invalid = [path for path in existing if path.is_symlink() or not path.is_file()]
        if invalid:
            raise FileExistsError(f"known_output_is_not_regular_file: {', '.join(path.name for path in invalid)}")
        for path in existing:
            path.unlink()
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def _print_atomic(report: dict[str, Any], output: Path, summary: bool) -> None:
    if summary:
        print(json.dumps(build_cli_summary(report, output), separators=(",", ":")))
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))


def _write_atomic_failure(
    args: argparse.Namespace, output: Path, variant: str, gate: str, code: str, message: str, details: dict[str, Any],
) -> int:
    report = build_failure_report(variant, gate, code, message, details)
    placeholder = np.zeros((1, 1, 3), np.uint8)
    write_atomic_files(report, placeholder, placeholder, output)
    _print_atomic(report, output, args.summary)
    return 2


def _write_debug(output: Path, reference: np.ndarray, actual: np.ndarray) -> None:
    cv2.imwrite(str(output / "aligned-reference.png"), reference)
    cv2.imwrite(str(output / "aligned-actual.png"), actual)
    cv2.imwrite(str(output / "side-by-side.png"), np.concatenate([reference, actual], axis=1))


def _align(
    args: argparse.Namespace, reference: np.ndarray, actual: np.ndarray, options: dict[str, Any], output: Path,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]] | int:
    try:
        return align_pair(reference, actual, **options)
    except ValueError as error:
        if not args.legacy:
            return _write_atomic_failure(args, output, "blocked", "alignment", "alignment_unsafe", str(error), options)
        raise


def _run_legacy(args: argparse.Namespace, output: Path, reference: np.ndarray, actual: np.ndarray, valid_full: np.ndarray) -> int:
    options = {
        "mode": args.alignment_mode, "max_shift": args.max_shift,
        "min_overlap_ratio": args.min_overlap_ratio, "min_alignment_score": args.min_alignment_score,
    }
    aligned = _align(args, reference, actual, options, output)
    aligned_reference, aligned_actual, alignment = aligned
    ref_x0, ref_y0, ref_x1, ref_y1 = alignment["reference_bounds"]
    valid = valid_full[ref_y0:ref_y1, ref_x0:ref_x1]
    parameters, profile_payload = load_profile(args.profile)
    report, artifacts = build_legacy_evidence(
        aligned_reference, aligned_actual, valid, parameters, alignment,
        reference_path=args.reference, actual_path=args.actual, mask_paths=args.mask,
        profile_label=str(args.profile.expanduser().resolve()) if args.profile else "built-in-default",
        profile_metadata=profile_payload.get("calibration") if profile_payload else None,
        reference_shape=reference.shape, actual_shape=actual.shape, execution_mode="legacy",
    )
    write_legacy_files(report, artifacts, output, prefixed=False)
    if args.debug_artifacts:
        _write_debug(output, aligned_reference, aligned_actual)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def _load_atomic_context(args: argparse.Namespace, reference: np.ndarray, actual: np.ndarray) -> tuple[Any, dict[str, Any], Any]:
    if args.profile:
        raise ProfileError("legacy_profile_not_proven")
    skill_dir = Path(__file__).resolve().parents[1]
    profile_path = args.renderer_profile or resolve_builtin_profile(
        skill_dir, args.reference_renderer, args.actual_renderer,
    )
    profile = load_atomic_profile(profile_path, args.reference_renderer, args.actual_renderer, skill_dir)
    calibration_args = (args.legacy_calibration_profile, args.legacy_calibration_report)
    if any(calibration_args) and not all(calibration_args):
        raise ProfileError("legacy_calibration_requires_profile_and_report")
    if all(calibration_args):
        profile = apply_legacy_calibration(profile, *calibration_args)
    metadata = load_optional_metadata(
        args.figma_metadata, args.dom_metadata,
        reference_extent=(reference.shape[1], reference.shape[0]),
        actual_extent=(actual.shape[1], actual.shape[0]),
    )
    verified_color_mismatch = any(
        fact["capture"].get("color_profile") == "mismatch"
        for fact in metadata.get("capture_facts", [])
        if fact["source_confidence"]["level"] == "high"
    )
    color_context = inspect_color_context(args.reference, args.actual, verified_mismatch=verified_color_mismatch)
    return profile, metadata, color_context


def _run_atomic(args: argparse.Namespace, output: Path, reference: np.ndarray, actual: np.ndarray, valid_full: np.ndarray) -> int:
    try:
        profile, metadata, color_context = _load_atomic_context(args, reference, actual)
    except ProfileError as error:
        return _write_atomic_failure(args, output, "error", "profile", "renderer_profile_invalid", str(error), {})
    alignment_options = {
        "mode": profile.alignment["mode"],
        "max_shift": int(profile.alignment["max_shift"]["value"]),
        "min_overlap_ratio": float(profile.alignment["min_overlap_ratio"]),
        "min_alignment_score": float(profile.alignment["min_alignment_score"]),
    }
    aligned = _align(args, reference, actual, alignment_options, output)
    if isinstance(aligned, int):
        return aligned
    aligned_reference, aligned_actual, alignment = aligned
    scale = scale_consistency_gate(
        reference, actual, alignment_options["max_shift"], profile.alignment["scale_consistency"],
        alignment_score=float(alignment["score"]),
    )
    if scale["status"] == "blocked":
        return _write_atomic_failure(
            args, output, "blocked", "scale_consistency", "scale_mismatch",
            "diagnostic scale differs from identity", scale,
        )
    capture_route = route_capture(metadata, args.reference_renderer, args.actual_renderer, scale, color_context)
    if capture_route["errors"]:
        selected = sorted(capture_route["errors"], key=lambda item: 0 if item["variant"] == "error" else 1)[0]
        gate = "profile" if selected["variant"] == "error" else "capture"
        return _write_atomic_failure(args, output, selected["variant"], gate, selected["code"], "verified capture mismatch", selected)

    ref_x0, ref_y0, ref_x1, ref_y1 = alignment["reference_bounds"]
    act_x0, act_y0, act_x1, act_y1 = alignment["actual_bounds"]
    metadata = project_metadata(metadata, alignment)
    if color_context.status == "normalized":
        color_context = replace(
            color_context,
            reference_normalized=color_context.reference_normalized[ref_y0:ref_y1, ref_x0:ref_x1],
            actual_normalized=color_context.actual_normalized[act_y0:act_y1, act_x0:act_x1],
        )
    valid = valid_full[ref_y0:ref_y1, ref_x0:ref_x1]
    atomic = evaluate_atomic(
        aligned_reference, aligned_actual, valid, profile,
        alignment_score=float(alignment["score"]), capture_conditions=capture_route["conditions"],
        metadata=metadata, color_context=color_context,
        color_metrics_available=capture_route["color_metrics_available"],
    )
    performance = atomic["performance"]
    if performance["charged_local_pixel_visits"] > 4 * performance["valid_pixel_count_p"]:
        return _write_atomic_failure(args, output, "blocked", "atomic_evidence", "charged_local_pixel_visits_gate_exceeded", "bbox-local pixel visits exceeded the v1.1 performance contract", performance)
    if performance["candidate_pairs_k"] > performance["candidate_limit"]:
        return _write_atomic_failure(args, output, "blocked", "atomic_evidence", "candidate_complexity_gate_exceeded", "entity candidate count exceeded the v1.1 performance contract", performance)

    report = build_complete_report(
        profile=profile, reference_path=args.reference, actual_path=args.actual, mask_paths=args.mask,
        reference_shape=reference.shape, actual_shape=actual.shape,
        reference_renderer=args.reference_renderer, actual_renderer=args.actual_renderer,
        metadata=metadata, scale=scale, alignment=alignment, atomic=atomic,
        capture_conditions_map=capture_route["conditions"], capture_limitations=capture_route["limitations"],
        color_audit=color_capture_audit(color_context), debug_artifacts=args.debug_artifacts,
        legacy_evidence=args.legacy_evidence,
    )
    if args.responsive_actual:
        try:
            responsive_screenshots = [(str(args.actual), actual)] + [
                (str(path), load_color(path)) for path in args.responsive_actual
            ]
        except (OSError, ValueError) as error:
            return _write_atomic_failure(args, output, "blocked", "input", "responsive_input_invalid", str(error), {})
        responsive = analyze_responsive(
            responsive_screenshots,
            profile.atomic_acceptance["algorithm_parameters"],
        )
        report["extensions"]["responsive"] = responsive
        report["artifacts"].update({
            "responsive_report": "responsive-report.json",
            "responsive_report_markdown": "responsive-report.md",
            "responsive_comparison": "responsive-comparison.png",
        })
        write_responsive_files(responsive, responsive_screenshots, output)
    write_atomic_files(report, aligned_reference, aligned_actual, output)
    if args.legacy_evidence:
        legacy_report, legacy_artifacts = build_legacy_evidence(
            aligned_reference, aligned_actual, valid, profile.legacy_parameters, alignment,
            reference_path=args.reference, actual_path=args.actual, mask_paths=args.mask,
            profile_label=str(profile.path), profile_metadata=None,
            reference_shape=reference.shape, actual_shape=actual.shape, execution_mode="legacy_evidence",
        )
        write_legacy_files(legacy_report, legacy_artifacts, output, prefixed=True)
    if args.debug_artifacts:
        _write_debug(output, aligned_reference, aligned_actual)
    _print_atomic(report, output, args.summary)
    return 0


def _run(args: argparse.Namespace, output: Path) -> int:
    try:
        reference, actual = load_color(args.reference), load_color(args.actual)
        valid_full = load_valid_mask(args.mask, reference.shape[:2])
    except (OSError, ValueError) as error:
        if not args.legacy:
            return _write_atomic_failure(args, output, "blocked", "input", "required_input_invalid", str(error), {})
        raise
    if args.legacy:
        return _run_legacy(args, output, reference, actual, valid_full)
    return _run_atomic(args, output, reference, actual, valid_full)


def main() -> int:
    args = parse_args()
    try:
        args = _normalize_args(args)
    except RuntimeArgsError as error:
        output = ensure_output(args.output, args.force)
        return _write_atomic_failure(args, output, "error", "input", "arguments_conflict", str(error), {})
    output = ensure_output(args.output, args.force)
    if args.reference is None or args.actual is None:
        missing = [side for side, value in (("reference", args.reference), ("actual", args.actual)) if value is None]
        if not args.legacy:
            return _write_atomic_failure(args, output, "blocked", "input", "required_input_missing", "both screenshots are required", {"missing": missing})
        raise ValueError("reference_and_actual_are_required")
    try:
        return _run(args, output)
    except EntityLimitExceeded as error:
        return _write_atomic_failure(
            args, output, "blocked", "atomic_evidence", str(error),
            f"{error.details['count']} exceeds limit {error.details['limit']}", error.details,
        )
    except Exception as error:
        if not args.legacy:
            return _write_atomic_failure(args, output, "error", "execution", "atomic_execution_error", str(error), {"type": type(error).__name__})
        raise


if __name__ == "__main__":
    raise SystemExit(main())
