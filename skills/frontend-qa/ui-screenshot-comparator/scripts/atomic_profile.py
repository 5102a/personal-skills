#!/usr/bin/env python3
"""Strict renderer-profile loader for the atomic screenshot evaluator."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any


REGISTRY_IDENTITY = {
    "registry_id": "ui-atomic-metrics",
    "schema_version": "1.1",
    "algorithm_version": "ui-atomic-v1.3.1",
}
REGISTRY_METRICS = {
    "entity_position_delta_aligned_px", "entity_size_delta_aligned_px",
    "entity_spacing_delta_aligned_px", "text_line_anchor_delta_aligned_px",
    "text_line_box_size_delta_aligned_px", "text_baseline_delta_aligned_px",
    "text_visual_height_delta_aligned_px",
    "text_foreground_color_delta_e00", "glyph_edge_distance_aligned_px",
    "glyph_ink_coverage_ratio_delta", "glyph_stroke_width_delta_aligned_px",
    "surface_core_color_delta_e00", "surface_coverage_ratio_delta",
    "border_edge_distance_aligned_px", "radius_edge_distance_aligned_px",
    "border_core_color_delta_e00", "shadow_offset_delta_aligned_px",
    "shadow_extent_delta_aligned_px", "shadow_opacity_profile_rmse",
    "icon_edge_distance_aligned_px", "icon_core_color_delta_e00",
}
SUPPORTED_PAIRS = {("web", "web"), ("figma", "web")}


class ProfileError(ValueError):
    """Raised when a renderer profile violates the closed v1.1 contract."""


@dataclass(frozen=True)
class AtomicProfile:
    payload: dict[str, Any]
    path: Path
    sha256: str
    registry_path: Path
    registry_sha256: str
    legacy_parameters: dict[str, Any]
    legacy_calibration_parent: dict[str, Any] | None = None

    @property
    def alignment(self) -> dict[str, Any]:
        return self.payload["alignment"]

    @property
    def atomic_acceptance(self) -> dict[str, Any]:
        return self.payload["atomic_acceptance"]

    def identity(self) -> dict[str, Any]:
        registry = dict(REGISTRY_IDENTITY)
        registry.update({"path": str(self.registry_path), "sha256": self.registry_sha256})
        return {
            "profile_name": self.payload["profile_name"],
            "schema_version": self.payload["schema_version"],
            "path": str(self.path),
            "sha256": self.sha256,
            "metric_registry": registry,
            "legacy_calibration_parent": self.legacy_calibration_parent,
        }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate_shape(value: Any, template: Any, path: str) -> None:
    """Use the reviewed built-in pair profile as the closed schema skeleton."""
    if isinstance(template, dict):
        if not isinstance(value, dict):
            raise ProfileError(f"profile_type_error:{path}:expected_object")
        missing = set(template) - set(value)
        unknown = set(value) - set(template)
        if missing or unknown:
            raise ProfileError(
                f"profile_fields_error:{path}:missing={sorted(missing)}:unknown={sorted(unknown)}"
            )
        for key in template:
            _validate_shape(value[key], template[key], f"{path}.{key}" if path else key)
        return
    if isinstance(template, list):
        if not isinstance(value, list) or len(value) != len(template):
            raise ProfileError(f"profile_list_shape_error:{path}")
        for index, (item, expected) in enumerate(zip(value, template)):
            _validate_shape(item, expected, f"{path}[{index}]")
        return
    if value is None:
        raise ProfileError(f"profile_null_forbidden:{path}")
    if _is_number(template):
        if not _is_number(value):
            raise ProfileError(f"profile_type_error:{path}:expected_number")
        if not math.isfinite(float(value)):
            raise ProfileError(f"profile_number_not_finite:{path}")
    elif type(value) is not type(template):
        raise ProfileError(f"profile_type_error:{path}:expected_{type(template).__name__}")


def _validate_semantics(payload: dict[str, Any], expected_pair: tuple[str, str], template: dict[str, Any]) -> None:
    if payload["schema_version"] != "1.1":
        raise ProfileError("unsupported_profile_schema_version")
    if not payload["profile_name"] or not isinstance(payload["profile_name"], str):
        raise ProfileError("invalid_profile_name")
    registry = payload["metric_registry"]
    if {key: registry[key] for key in REGISTRY_IDENTITY} != REGISTRY_IDENTITY:
        raise ProfileError("metric_registry_identity_mismatch")
    pair = (payload["renderer_pair"]["reference"], payload["renderer_pair"]["actual"])
    if pair not in SUPPORTED_PAIRS or pair != expected_pair:
        raise ProfileError(f"renderer_pair_mismatch:profile={pair}:requested={expected_pair}")
    alignment = payload["alignment"]
    if alignment["mode"] not in {"auto", "strict"}:
        raise ProfileError("invalid_alignment_mode")
    if alignment["max_shift"]["unit"] != "image_px" or not isinstance(alignment["max_shift"]["value"], int) or isinstance(alignment["max_shift"]["value"], bool) or alignment["max_shift"]["value"] < 0:
        raise ProfileError("invalid_alignment_max_shift")
    if not 0 < alignment["min_overlap_ratio"] <= 1:
        raise ProfileError("invalid_min_overlap_ratio")
    if not 0 <= alignment["min_alignment_score"] <= 1:
        raise ProfileError("invalid_min_alignment_score")
    scale = alignment["scale_consistency"]
    numeric_scale_fields = (
        "candidate_min", "candidate_max", "candidate_step", "identity_scale",
        "min_scale_delta", "min_correlation_gain", "max_axis_scale_disagreement",
        "min_axis_correlation_gain",
    )
    if any(not _is_number(scale[name]) or not math.isfinite(float(scale[name])) for name in numeric_scale_fields):
        raise ProfileError("scale_consistency_numeric_field_invalid")
    if not (
        scale["candidate_min"] == .95
        and scale["candidate_max"] == 1.05
        and scale["candidate_step"] == .005
        and scale["identity_scale"] == 1.0
        and scale["min_scale_delta"] == .005
        and scale["min_correlation_gain"] == .03
        and scale["confirmation_mode"] == "axis_consensus_v1"
        and 0 < scale["max_axis_scale_disagreement"] <= scale["candidate_step"]
        and 0 <= scale["min_axis_correlation_gain"] <= 1
        and scale["ambiguous_action"] == "pass"
        and scale["common_support_required"] is False
        and scale["diagnostic_resample_only"] is True
        and scale["mismatch_action"] == "blocked"
    ):
        raise ProfileError("scale_consistency_contract_mismatch")
    if alignment["allowed_transforms"] != ["integer_translation", "intersection_crop"]:
        raise ProfileError("unsafe_alignment_transform")

    legacy, expected_legacy = payload["legacy_pixel_parameters"], template["legacy_pixel_parameters"]
    if legacy["purpose"] != "legacy_evidence_only":
        raise ProfileError("legacy_purpose_mismatch")
    for name in ("structure", "delta_e"):
        if {key: legacy["normalization"][name][key] for key in ("input", "unit")} != {key: expected_legacy["normalization"][name][key] for key in ("input", "unit")}:
            raise ProfileError(f"legacy_normalization_contract_mismatch:{name}")
        if legacy["normalization"][name]["divisor"] <= 0:
            raise ProfileError(f"legacy_normalization_divisor_invalid:{name}")
    for name, value in legacy["thresholds"].items():
        if value["unit"] != expected_legacy["thresholds"][name]["unit"]:
            raise ProfileError(f"legacy_threshold_unit_mismatch:{name}")
    if not 0 < legacy["thresholds"]["combined_error_threshold"]["value"] <= 1:
        raise ProfileError("legacy_combined_error_threshold_invalid")
    minimum_pixels = legacy["thresholds"]["min_defect_pixels"]["value"]
    if not isinstance(minimum_pixels, int) or isinstance(minimum_pixels, bool) or minimum_pixels <= 0:
        raise ProfileError("legacy_min_defect_pixels_invalid")
    if not 0 <= legacy["thresholds"]["failure_changed_pixel_ratio"]["value"] <= 1:
        raise ProfileError("legacy_failure_ratio_invalid")

    acceptance = payload["atomic_acceptance"]
    if acceptance["algorithm_parameters"] != template["atomic_acceptance"]["algorithm_parameters"]:
        raise ProfileError("algorithm_parameters_contract_mismatch")
    contract = acceptance["entity_contract"]
    if contract != template["atomic_acceptance"]["entity_contract"]:
        raise ProfileError("entity_contract_mismatch")
    categories = acceptance["category_thresholds"]
    metric_names = {name for metrics in categories.values() for name in metrics}
    if metric_names != REGISTRY_METRICS or sum(len(metrics) for metrics in categories.values()) != 21:
        raise ProfileError("profile_metric_set_mismatch")
    if "text_background_color_delta_e00" in metric_names:
        raise ProfileError("profile_metric_set_mismatch")
    for category, metrics in categories.items():
        for name, threshold in metrics.items():
            if threshold["scope"] != {"space_id": "aligned_px"}:
                raise ProfileError(f"metric_scope_mismatch:{category}:{name}")
            if threshold["pass_max"] < 0 or threshold["warn_max"] < threshold["pass_max"]:
                raise ProfileError(f"metric_threshold_invalid:{category}:{name}")
            domain = threshold["value_domain"]
            if domain["minimum"] != 0:
                raise ProfileError(f"metric_domain_invalid:{name}")
            if "maximum" in domain and domain["maximum"] <= domain["minimum"]:
                raise ProfileError(f"metric_domain_invalid:{name}")
            if "maximum" in domain and threshold["warn_max"] > domain["maximum"]:
                raise ProfileError(f"metric_threshold_exceeds_domain:{category}:{name}")
            expected = template["atomic_acceptance"]["category_thresholds"][category][name]
            if threshold["value_domain"] != expected["value_domain"] or threshold["scope"] != expected["scope"]:
                raise ProfileError(f"metric_contract_mismatch:{category}:{name}")
    for key in ("source_normalization", "confidence_policy", "blocking_rules"):
        if payload["atomic_acceptance"][key] != template["atomic_acceptance"][key]:
            raise ProfileError(f"atomic_policy_contract_mismatch:{key}")


def _validate_legacy_weights(weights: Any) -> dict[str, float]:
    if (
        not isinstance(weights, dict)
        or set(weights) != {"structure", "color", "edge"}
        or any(
            not _is_number(value) or not math.isfinite(float(value)) or value < 0
            for value in weights.values()
        )
        or abs(sum(weights.values()) - 1) > 1e-9
    ):
        raise ProfileError("legacy_weights_invalid")
    return dict(weights)


def _legacy_parameters(payload: dict[str, Any]) -> dict[str, Any]:
    legacy = payload["legacy_pixel_parameters"]
    weights = _validate_legacy_weights(legacy["weights"])
    return {
        "weights": weights,
        "normalization": {
            "structure": float(legacy["normalization"]["structure"]["divisor"]),
            "delta_e": float(legacy["normalization"]["delta_e"]["divisor"]),
        },
        **{
            name: value["value"]
            for name, value in legacy["thresholds"].items()
        },
    }


def load_atomic_profile(
    path: Path,
    reference_renderer: str,
    actual_renderer: str,
    skill_dir: Path,
) -> AtomicProfile:
    expected_pair = (reference_renderer, actual_renderer)
    if expected_pair not in SUPPORTED_PAIRS:
        raise ProfileError(f"unsupported_renderer_pair:{expected_pair}")
    resolved = path.expanduser().resolve()
    try:
        payload = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ProfileError(f"profile_read_failed:{error}") from error
    if not isinstance(payload, dict):
        raise ProfileError("profile_root_must_be_object")
    canonical_name = "web-web-strict.json" if expected_pair == ("web", "web") else "figma-web-balanced.json"
    canonical_path = skill_dir / "assets/templates/profiles" / canonical_name
    template = json.loads(canonical_path.read_text(encoding="utf-8"))
    _validate_shape(payload, template, "")
    _validate_semantics(payload, expected_pair, template)

    registry_rel = payload["metric_registry"]["path"]
    registry_path = (skill_dir / registry_rel).resolve()
    if registry_path != (skill_dir / "references/metric-registry.md").resolve():
        raise ProfileError("metric_registry_path_mismatch")
    if not registry_path.is_file():
        raise ProfileError("metric_registry_missing")
    return AtomicProfile(
        payload=payload,
        path=resolved,
        sha256=sha256_file(resolved),
        registry_path=registry_path,
        registry_sha256=sha256_file(registry_path),
        legacy_parameters=_legacy_parameters(payload),
    )


def resolve_builtin_profile(skill_dir: Path, reference_renderer: str, actual_renderer: str) -> Path:
    pair = (reference_renderer, actual_renderer)
    if pair == ("web", "web"):
        return skill_dir / "assets/templates/profiles/web-web-strict.json"
    if pair == ("figma", "web"):
        return skill_dir / "assets/templates/profiles/figma-web-balanced.json"
    raise ProfileError(f"unsupported_renderer_pair:{pair}")


def _validate_calibrated_parameters(parameters: Any) -> dict[str, Any]:
    if not isinstance(parameters, dict) or set(parameters) != {"weights", "normalization", "combined_error_threshold", "min_defect_pixels", "failure_changed_pixel_ratio"}:
        raise ProfileError("legacy_calibration_parameters_shape_invalid")
    weights, normalization = parameters["weights"], parameters["normalization"]
    _validate_legacy_weights(weights)
    if not isinstance(normalization, dict) or set(normalization) != {"structure", "delta_e"} or any(not _is_number(value) or value <= 0 for value in normalization.values()):
        raise ProfileError("legacy_calibration_normalization_invalid")
    if not _is_number(parameters["combined_error_threshold"]) or not 0 < parameters["combined_error_threshold"] <= 1:
        raise ProfileError("legacy_calibration_threshold_invalid")
    if not isinstance(parameters["min_defect_pixels"], int) or isinstance(parameters["min_defect_pixels"], bool) or parameters["min_defect_pixels"] <= 0:
        raise ProfileError("legacy_calibration_min_pixels_invalid")
    if not _is_number(parameters["failure_changed_pixel_ratio"]) or not 0 <= parameters["failure_changed_pixel_ratio"] <= 1:
        raise ProfileError("legacy_calibration_failure_ratio_invalid")
    return json.loads(json.dumps(parameters))


def apply_legacy_calibration(base: AtomicProfile, calibration_profile_path: Path, calibration_report_path: Path) -> AtomicProfile:
    profile_path = calibration_profile_path.expanduser().resolve()
    report_path = calibration_report_path.expanduser().resolve()
    try:
        child = json.loads(profile_path.read_text(encoding="utf-8"))
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ProfileError(f"legacy_calibration_read_failed:{error}") from error
    if child.get("schema_version") != 1:
        raise ProfileError("legacy_calibration_schema_invalid")
    parameters = _validate_calibrated_parameters(child.get("parameters"))
    if report.get("status") != "complete" or report.get("accepted") is not True:
        raise ProfileError("legacy_calibration_not_accepted")
    if Path(report.get("profile_path", "")).expanduser().resolve() != profile_path:
        raise ProfileError("legacy_calibration_profile_path_mismatch")
    if report.get("selected", {}).get("parameters") != child.get("parameters"):
        raise ProfileError("legacy_calibration_selected_parameters_mismatch")
    expected_base = {
        "profile_name": base.payload["profile_name"], "schema_version": "1.1",
        "path": str(base.path), "sha256": base.sha256,
    }
    if report.get("base_profile_identity") != expected_base:
        raise ProfileError("legacy_calibration_base_identity_mismatch")
    proof = {
        "calibration_profile_path": str(profile_path), "calibration_profile_sha256": sha256_file(profile_path),
        "calibration_report_path": str(report_path), "calibration_report_sha256": sha256_file(report_path),
        "accepted": True, "base_profile_identity": expected_base,
        "inheritance_scope": ["legacy_pixel_parameters"],
    }
    return replace(base, legacy_parameters=parameters, legacy_calibration_parent=proof)
