#!/usr/bin/env python3
"""Deterministic structure, binding, text-fit, and geometry validator for Excalidraw v2 scenes."""

from __future__ import annotations

import argparse
import json
import math
import unicodedata
from pathlib import Path
from typing import Any

REQUIRED_ELEMENT_FIELDS = (
    "id",
    "type",
    "x",
    "y",
    "width",
    "height",
    "strokeColor",
    "backgroundColor",
    "fillStyle",
    "strokeWidth",
    "strokeStyle",
    "roughness",
    "opacity",
    "seed",
    "version",
    "versionNonce",
)

SUPPORTED_TYPES = {
    "rectangle",
    "ellipse",
    "diamond",
    "text",
    "arrow",
    "line",
    "freedraw",
    "image",
    "frame",
}

SHAPE_TYPES = {"rectangle", "ellipse", "diamond"}


def visual_units(line: str) -> float:
    """Estimate line width in fontSize units (CJK wide chars ~1.05, ASCII ~0.62)."""
    total = 0.0
    for ch in line:
        if unicodedata.east_asian_width(ch) in ("W", "F"):
            total += 1.05
        elif ch.isspace():
            total += 0.35
        elif ch.isupper():
            total += 0.68
        else:
            total += 0.58
    return total


def estimate_text_box(text: str, font_size: float, line_height: float = 1.25) -> tuple[float, float]:
    lines = text.splitlines() or [""]
    max_units = max((visual_units(line) for line in lines), default=0.0)
    est_w = max_units * font_size
    est_h = len(lines) * font_size * line_height
    return est_w, est_h


def rect_of(el: dict[str, Any]) -> tuple[float, float, float, float]:
    x = float(el["x"])
    y = float(el["y"])
    w = float(el["width"])
    h = float(el["height"])
    x1, x2 = (x, x + w) if w >= 0 else (x + w, x)
    y1, y2 = (y, y + h) if h >= 0 else (y + h, y)
    return x1, y1, x2, y2


def contains_box(outer: tuple[float, float, float, float], inner: tuple[float, float, float, float], tol: float = 4.0) -> bool:
    return (
        outer[0] - tol <= inner[0]
        and outer[1] - tol <= inner[1]
        and outer[2] + tol >= inner[2]
        and outer[3] + tol >= inner[3]
    )


def boxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], margin: float = 2.0) -> bool:
    return (
        a[0] + margin < b[2]
        and a[2] - margin > b[0]
        and a[1] + margin < b[3]
        and a[3] - margin > b[1]
    )


def validate_scene(data: Any) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(data, dict):
        return {
            "passed": False,
            "errors": ["root JSON value must be an object"],
            "warnings": [],
            "stats": {},
        }

    if data.get("type") != "excalidraw":
        errors.append(f"top-level 'type' must be 'excalidraw' (got {data.get('type')!r})")
    if data.get("version") != 2:
        errors.append(f"top-level 'version' must be 2 (got {data.get('version')!r})")
    if not isinstance(data.get("elements"), list):
        errors.append("top-level 'elements' must be a list")
    if not isinstance(data.get("appState"), dict):
        errors.append("top-level 'appState' must be an object")
    if not isinstance(data.get("files"), dict):
        errors.append("top-level 'files' must be an object")

    raw_elements = data.get("elements") if isinstance(data.get("elements"), list) else []
    active_elements: list[tuple[int, dict[str, Any]]] = []
    by_id: dict[str, dict[str, Any]] = {}
    index_by_id: dict[str, int] = {}

    for idx, el in enumerate(raw_elements):
        if not isinstance(el, dict):
            errors.append(f"elements[{idx}]: must be an object")
            continue
        if el.get("isDeleted") is True:
            continue

        el_id = el.get("id")
        if not isinstance(el_id, str) or not el_id.strip():
            errors.append(f"elements[{idx}]: missing non-empty string 'id'")
            continue
        if el_id in by_id:
            errors.append(f"elements[{idx}]: duplicate id '{el_id}'")
            continue

        missing = [field for field in REQUIRED_ELEMENT_FIELDS if field not in el]
        if missing:
            errors.append(f"element '{el_id}': missing required fields {missing}")

        el_type = el.get("type")
        if not isinstance(el_type, str) or el_type not in SUPPORTED_TYPES:
            errors.append(f"element '{el_id}': unsupported type {el_type!r}")

        for num_field in ("x", "y", "width", "height"):
            val = el.get(num_field)
            if type(val) not in (int, float) or not math.isfinite(val):
                errors.append(f"element '{el_id}': field '{num_field}' must be numeric")

        by_id[el_id] = el
        index_by_id[el_id] = idx
        active_elements.append((idx, el))

    if errors:
        return {"passed": False, "errors": errors, "warnings": warnings, "stats": {}}

    # Build boundElements lookup for active elements
    bound_map: dict[str, dict[str, str]] = {}
    for _, el in active_elements:
        el_id = el["id"]
        be = el.get("boundElements")
        entry_map: dict[str, str] = {}
        if be is not None:
            if not isinstance(be, list):
                errors.append(f"element '{el_id}': 'boundElements' must be a list or null")
            else:
                for item in be:
                    if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                        errors.append(f"element '{el_id}': invalid boundElements entry {item!r}")
                        continue
                    bid = item["id"]
                    btype = str(item.get("type", ""))
                    entry_map[bid] = btype
                    if bid not in by_id:
                        errors.append(f"element '{el_id}': boundElements references missing id '{bid}'")
        bound_map[el_id] = entry_map

    # Type-specific checks: text, arrow/line
    for _, el in active_elements:
        el_id = el["id"]
        el_type = el.get("type")

        if el_type == "text":
            text_val = el.get("text")
            if not isinstance(text_val, str) or not text_val.strip():
                errors.append(f"text '{el_id}': missing non-empty 'text'")
                continue
            font_size = el.get("fontSize")
            if not isinstance(font_size, (int, float)) or font_size <= 0:
                errors.append(f"text '{el_id}': invalid 'fontSize' ({font_size!r})")
                font_size = 16.0
            elif font_size < 12:
                errors.append(f"text '{el_id}': fontSize {font_size} is below hard minimum 12")
            elif font_size < 14:
                warnings.append(f"text '{el_id}': fontSize {font_size} is below recommended minimum 14")

            line_height = el.get("lineHeight", 1.25)
            if not isinstance(line_height, (float, int)) or not math.isfinite(line_height) or line_height <= 0:
                errors.append(f"text '{el_id}': invalid lineHeight")
                continue
            cid = el.get("containerId")
            if cid is not None:
                if not isinstance(cid, str) or cid not in by_id:
                    errors.append(f"text '{el_id}': containerId '{cid}' does not exist")
                else:
                    if bound_map.get(cid, {}).get(el_id) != "text":
                        errors.append(
                            f"text '{el_id}': asymmetric binding — container '{cid}' is missing "
                            f"{{\"id\": \"{el_id}\", \"type\": \"text\"}} in boundElements"
                        )
                    container = by_id[cid]
                    if container.get("type") in SHAPE_TYPES:
                        est_w, est_h = estimate_text_box(text_val, float(font_size), line_height)
                        cw = abs(float(container.get("width", 0)))
                        ch = abs(float(container.get("height", 0)))
                        # Diamond usable inner area is narrower than its outer bounding box
                        pad_x = cw * 0.28 if container.get("type") == "diamond" else 16.0
                        pad_y = ch * 0.24 if container.get("type") == "diamond" else 12.0
                        if est_w > cw - pad_x:
                            errors.append(
                                f"text '{el_id}': estimated text width {est_w:.1f}px overflows "
                                f"container '{cid}' usable width {max(0.0, cw - pad_x):.1f}px"
                            )
                        if est_h > ch - pad_y:
                            errors.append(
                                f"text '{el_id}': estimated text height {est_h:.1f}px overflows "
                                f"container '{cid}' usable height {max(0.0, ch - pad_y):.1f}px"
                            )
                    elif container.get("type") == "arrow":
                        if visual_units(text_val.replace("\n", " ")) > 16.0:
                            warnings.append(
                                f"text '{el_id}': arrow label '{text_val}' is long; keep <= 6 CJK or 12 ASCII chars"
                            )

        elif el_type in ("arrow", "line"):
            pts = el.get("points")
            if not isinstance(pts, list) or len(pts) < 2:
                errors.append(f"{el_type} '{el_id}': 'points' must be a list of at least 2 [x, y] pairs")
            else:
                valid_pts = True
                for p in pts:
                    if not (isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float)) for v in p)):
                        errors.append(f"{el_type} '{el_id}': invalid point {p!r}")
                        valid_pts = False
                        break
                if valid_pts and (abs(pts[0][0]) > 1e-6 or abs(pts[0][1]) > 1e-6):
                    errors.append(f"{el_type} '{el_id}': first point must be [0, 0] (got {pts[0]!r})")

            if el_type == "arrow":
                for bind_key in ("startBinding", "endBinding"):
                    binding = el.get(bind_key)
                    if binding is None:
                        continue
                    if not isinstance(binding, dict) or not isinstance(binding.get("elementId"), str):
                        errors.append(f"arrow '{el_id}': invalid {bind_key} {binding!r}")
                        continue
                    target_id = binding["elementId"]
                    if target_id not in by_id:
                        errors.append(f"arrow '{el_id}': {bind_key} references missing element '{target_id}'")
                    elif bound_map.get(target_id, {}).get(el_id) != "arrow":
                        errors.append(
                            f"arrow '{el_id}': asymmetric {bind_key} — target '{target_id}' is missing "
                            f"{{\"id\": \"{el_id}\", \"type\": \"arrow\"}} in boundElements"
                        )

    # Reciprocal check: boundElements entries pointing to text/arrow must match back
    for owner_id, entries in bound_map.items():
        for bid, btype in entries.items():
            if bid not in by_id:
                continue
            target = by_id[bid]
            if btype == "text" and target.get("type") == "text":
                if target.get("containerId") != owner_id:
                    errors.append(
                        f"element '{owner_id}': boundElements lists text '{bid}', "
                        f"but text.containerId is {target.get('containerId')!r}"
                    )
            elif btype == "arrow" and target.get("type") == "arrow":
                if any(target.get(key) is not None and not isinstance(target[key], dict)
                       for key in ("startBinding", "endBinding")):
                    continue
                sb = (target.get("startBinding") or {}).get("elementId")
                eb = (target.get("endBinding") or {}).get("elementId")
                if owner_id not in (sb, eb):
                    errors.append(
                        f"element '{owner_id}': boundElements lists arrow '{bid}', "
                        f"but arrow bindings are start={sb!r}, end={eb!r}"
                    )

    # Shape overlap & container z-order checks
    shapes = [
        (idx, el, rect_of(el))
        for idx, el in active_elements
        if el.get("type") in SHAPE_TYPES
        and isinstance(el.get("x"), (int, float))
        and isinstance(el.get("y"), (int, float))
        and isinstance(el.get("width"), (int, float))
        and isinstance(el.get("height"), (int, float))
    ]

    container_ids: set[str] = set()
    for i in range(len(shapes)):
        idx_a, el_a, box_a = shapes[i]
        id_a = el_a["id"]
        for j in range(i + 1, len(shapes)):
            idx_b, el_b, box_b = shapes[j]
            id_b = el_b["id"]
            if not boxes_overlap(box_a, box_b):
                continue
            a_contains_b = contains_box(box_a, box_b)
            b_contains_a = contains_box(box_b, box_a)
            if a_contains_b and not b_contains_a:
                container_ids.add(id_a)
                # idx_a < idx_b is already true since j > i (good z-order)
            elif b_contains_a and not a_contains_b:
                container_ids.add(id_b)
                # Child appeared BEFORE container in elements list -> container covers child!
                errors.append(
                    f"z-order error: container '{id_b}' (index {idx_b}) appears after "
                    f"enclosed node '{id_a}' (index {idx_a}) and will cover it"
                )
            else:
                errors.append(f"overlapping shapes: '{id_a}' intersects '{id_b}' without containment")

    primary_nodes = [el for _, el, _ in shapes if el["id"] not in container_ids]
    if len(primary_nodes) > 12:
        warnings.append(
            f"high node density: {len(primary_nodes)} primary nodes (> 12); consider splitting into overview + sub-flow"
        )
    if len(container_ids) > 4:
        warnings.append(f"many group containers: {len(container_ids)} (> 4); consider simplifying boundaries")

    # Spacing check between sibling primary nodes (minimum gap < 24px warns)
    for i in range(len(shapes)):
        _, el_a, box_a = shapes[i]
        if el_a["id"] in container_ids:
            continue
        for j in range(i + 1, len(shapes)):
            _, el_b, box_b = shapes[j]
            if el_b["id"] in container_ids:
                continue
            dx = max(0.0, max(box_b[0] - box_a[2], box_a[0] - box_b[2]))
            dy = max(0.0, max(box_b[1] - box_a[3], box_a[1] - box_b[3]))
            gap = math.hypot(dx, dy)
            if 0.0 < gap < 24.0:
                warnings.append(
                    f"tight spacing: '{el_a['id']}' and '{el_b['id']}' are only {gap:.1f}px apart (recommend >= 56px)"
                )

    stats = {
        "total_active_elements": len(active_elements),
        "primary_nodes": len(primary_nodes),
        "containers": len(container_ids),
        "arrows": sum(1 for _, e in active_elements if e.get("type") == "arrow"),
        "texts": sum(1 for _, e in active_elements if e.get("type") == "text"),
    }

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "stats": stats,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate an Excalidraw v2 JSON scene.")
    parser.add_argument("scene", type=Path, help="Path to .excalidraw JSON file")
    parser.add_argument("--strict", action="store_true", help="Treat warnings as failures")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    if not args.scene.is_file():
        report = {
            "passed": False,
            "errors": [f"file not found: {args.scene}"],
            "warnings": [],
            "stats": {},
        }
    else:
        try:
            data = json.loads(args.scene.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            report = {
                "passed": False,
                "errors": [f"invalid JSON: {exc}"],
                "warnings": [],
                "stats": {},
            }
        else:
            report = validate_scene(data)

    passed = report["passed"] and (not args.strict or len(report["warnings"]) == 0)
    report["passed"] = passed

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        stats = report.get("stats", {})
        print(
            f"Scene: {args.scene} | elements={stats.get('total_active_elements', 0)} "
            f"nodes={stats.get('primary_nodes', 0)} containers={stats.get('containers', 0)} "
            f"arrows={stats.get('arrows', 0)}"
        )
        for w in report["warnings"]:
            print(f"  [WARN] {w}")
        for e in report["errors"]:
            print(f"  [FAIL] {e}")
        print(f"RESULT: {'PASS' if passed else 'FAIL'}")

    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
