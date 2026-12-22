#!/usr/bin/env python3
"""Static structural, security, typography, text-fit, and geometry validator for custom SVG diagrams."""

from __future__ import annotations

import argparse
import json
import math
import re
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

SKIP_SUBTREES = {"defs", "clipPath", "pattern", "marker", "mask", "symbol", "title", "desc", "metadata"}
EXTERNAL_URL_RE = re.compile(r"""@import|url\s*\((?!\s*['"]?#)""", re.I)
NUMBER_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)")


def local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def parse_number(raw: str | None) -> float | None:
    if not raw:
        return None
    m = NUMBER_RE.match(raw.strip())
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def visual_units(text: str) -> float:
    total = 0.0
    for ch in text:
        if unicodedata.east_asian_width(ch) in ("W", "F"):
            total += 1.05
        elif ch.isspace():
            total += 0.35
        elif ch.isupper():
            total += 0.68
        else:
            total += 0.58
    return total


def boxes_overlap(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
    margin: float = 2.0,
) -> bool:
    return (
        a[0] + margin < b[2]
        and a[2] - margin > b[0]
        and a[1] + margin < b[3]
        and a[3] - margin > b[1]
    )


def contains_box(
    outer: tuple[float, float, float, float],
    inner: tuple[float, float, float, float],
    tol: float = 4.0,
) -> bool:
    return (
        outer[0] - tol <= inner[0]
        and outer[1] - tol <= inner[1]
        and outer[2] + tol >= inner[2]
        and outer[3] + tol >= inner[3]
    )


def parse_viewbox(root: ET.Element) -> tuple[float, float, float, float] | None:
    vb = root.attrib.get("viewBox")
    if not vb:
        return None
    nums = [float(x) for x in NUMBER_RE.findall(vb)]
    if len(nums) != 4 or nums[2] <= 0 or nums[3] <= 0:
        return None
    return nums[0], nums[1], nums[2], nums[3]


def parse_transform_translate(transform: str | None) -> tuple[float, float]:
    if not transform:
        return 0.0, 0.0
    dx, dy = 0.0, 0.0
    for m in re.finditer(r"translate\(\s*([^)]+)\)", transform):
        nums = [float(x) for x in NUMBER_RE.findall(m.group(1))]
        if len(nums) >= 1:
            dx += nums[0]
        if len(nums) >= 2:
            dy += nums[1]
    return dx, dy


def validate_svg_text(
    svg_text: str,
    *,
    whiteboard_compat: bool = False,
    check_ratio: bool = True,
    min_ratio: float = 1.25,
    max_ratio: float = 2.25,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as exc:
        return {
            "passed": False,
            "errors": [f"invalid XML: {exc}"],
            "warnings": [],
            "stats": {},
        }

    if local_tag(root.tag) != "svg":
        errors.append(f"root element must be <svg>, got <{local_tag(root.tag)}>")
        return {"passed": False, "errors": errors, "warnings": warnings, "stats": {}}

    vb = parse_viewbox(root)
    if vb is None:
        errors.append("missing or invalid numeric viewBox attribute on <svg>")
        vx, vy, vw, vh = 0.0, 0.0, 0.0, 0.0
    else:
        vx, vy, vw, vh = vb

    # Security & offline self-containment checks across the full tree
    whiteboard_issues: list[str] = []
    root_ff = root.attrib.get("font-family") or ""
    if "'" in root_ff or root_ff.strip().startswith("-apple-system"):
        whiteboard_issues.append(
            "root <svg font-family> uses single quotes or leading -apple-system (may drop font inheritance in whiteboard parsers)"
        )
    for el in root.iter():
        tag = local_tag(el.tag)
        if tag in ("foreignObject", "animate", "set", "animateTransform", "animateMotion"):
            errors.append(f"unsupported active element <{tag}>")
        if tag == "script":
            errors.append("forbidden <script> element inside standalone SVG")
        if tag in ("pattern", "clipPath", "mask"):
            whiteboard_issues.append(f"whiteboard-incompatible element <{tag}> found")
        if tag == "style" and el.text and EXTERNAL_URL_RE.search(el.text):
            errors.append("forbidden external URL inside <style> block (SVG must be offline self-contained)")
        for attr_name, attr_val in el.attrib.items():
            aname = local_tag(attr_name).lower()
            if (aname in ("href", "src", "base") and not attr_val.strip().startswith("#")) or EXTERNAL_URL_RE.search(attr_val):
                errors.append(f"forbidden external URL in <{tag} {aname}={attr_val!r}>")
            elif aname.startswith("on"):
                errors.append(f"forbidden inline event handler '{aname}' on <{tag}>")

    # Walk rendered elements (excluding <defs> etc.)
    rects: list[dict[str, Any]] = []
    texts: list[dict[str, Any]] = []
    backdrop_rects: list[str] = []
    order_counter = 0

    def walk(node: ET.Element, ox: float, oy: float, inherited_font_size: float) -> None:
        nonlocal order_counter
        tag = local_tag(node.tag)
        if tag in SKIP_SUBTREES:
            return
        tx, ty = parse_transform_translate(node.attrib.get("transform"))
        cx, cy = ox + tx, oy + ty
        fs = parse_number(node.attrib.get("font-size")) or inherited_font_size

        if tag == "rect":
            rx = parse_number(node.attrib.get("x"))
            ry = parse_number(node.attrib.get("y"))
            rw = parse_number(node.attrib.get("width"))
            rh = parse_number(node.attrib.get("height"))
            if rx is not None and ry is not None and rw is not None and rh is not None and rw > 0 and rh > 0:
                ax, ay = cx + rx, cy + ry
                role = (node.attrib.get("data-role") or "").strip().lower()
                # Detect full-canvas backdrop rectangles
                is_backdrop = (vw > 0 and vh > 0 and (rw * rh) >= (vw * vh * 0.9))
                if is_backdrop:
                    fill_val = (node.attrib.get("fill") or "").strip().lower()
                    if fill_val not in ("none", "transparent", ""):
                        backdrop_rects.append(node.attrib.get("id") or f"backdrop@{ax:.0f},{ay:.0f}")
                else:
                    order_counter += 1
                    rects.append({
                        "order": order_counter,
                        "id": node.attrib.get("id") or f"rect#{order_counter}",
                        "role": role,
                        "box": (ax, ay, ax + rw, ay + rh),
                        "w": rw,
                        "h": rh,
                    })

        elif tag == "text":
            raw_text = "".join(node.itertext()).strip()
            if raw_text:
                x_val = parse_number(node.attrib.get("x"))
                y_val = parse_number(node.attrib.get("y"))
                if x_val is not None and y_val is not None:
                    ax, ay = cx + x_val, cy + y_val
                    anchor = (node.attrib.get("text-anchor") or "start").strip().lower()
                    est_w = visual_units(raw_text) * fs
                    if anchor == "middle":
                        tx1, tx2 = ax - est_w / 2.0, ax + est_w / 2.0
                    elif anchor == "end":
                        tx1, tx2 = ax - est_w, ax
                    else:
                        tx1, tx2 = ax, ax + est_w
                    ty1, ty2 = ay - fs * 0.85, ay + fs * 0.2
                    order_counter += 1
                    texts.append({
                        "order": order_counter,
                        "text": raw_text,
                        "x": ax,
                        "y": ay,
                        "font_size": fs,
                        "anchor": anchor,
                        "box": (tx1, ty1, tx2, ty2),
                    })

        for child in node:
            walk(child, cx, cy, fs)

    root_fs = parse_number(root.attrib.get("font-size")) or 14.0
    walk(root, 0.0, 0.0, root_fs)

    # Classify cards vs groups
    has_explicit_roles = any(r["role"] in ("card", "group") for r in rects)
    cards: list[dict[str, Any]] = []
    groups: list[dict[str, Any]] = []

    if has_explicit_roles:
        for r in rects:
            if r["role"] == "card":
                cards.append(r)
            elif r["role"] == "group":
                groups.append(r)
    else:
        # Heuristic fallback for arbitrary SVGs without data-role annotations
        candidates = [r for r in rects if r["w"] >= 70.0 and r["h"] >= 36.0]
        container_orders: set[int] = set()
        for i, a in enumerate(candidates):
            for j, b in enumerate(candidates):
                if i != j and contains_box(a["box"], b["box"]) and not contains_box(b["box"], a["box"]):
                    container_orders.add(a["order"])
        for r in candidates:
            if r["order"] in container_orders:
                groups.append(r)
            else:
                cards.append(r)

    # ViewBox clipping checks
    if vb is not None:
        vb_box = (vx, vy, vx + vw, vy + vh)
        for r in cards + groups:
            if not contains_box(vb_box, r["box"], tol=2.0):
                errors.append(f"rect '{r['id']}' extends outside viewBox {vb}")
        for t in texts:
            if not contains_box(vb_box, t["box"], tol=6.0):
                errors.append(f"text {t['text']!r} extends outside viewBox {vb}")

    # Font size checks
    for t in texts:
        if t["font_size"] < 11.0:
            errors.append(f"text {t['text']!r}: font-size {t['font_size']:.1f}px is below hard minimum 11px")
        elif t["font_size"] < 12.0:
            warnings.append(f"text {t['text']!r}: font-size {t['font_size']:.1f}px is below recommended minimum 12px")

    # Card overlap checks
    for i in range(len(cards)):
        for j in range(i + 1, len(cards)):
            a, b = cards[i], cards[j]
            if boxes_overlap(a["box"], b["box"], margin=2.0):
                if not contains_box(a["box"], b["box"]) and not contains_box(b["box"], a["box"]):
                    errors.append(f"overlapping cards: '{a['id']}' intersects '{b['id']}'")

    # Group z-order checks (a group enclosing a card must appear before the card)
    for g in groups:
        for c in cards:
            if contains_box(g["box"], c["box"]) and g["order"] > c["order"]:
                errors.append(f"z-order error: group '{g['id']}' appears after enclosed card '{c['id']}'")

    # Card text-fit check
    for t in texts:
        tx, ty = t["x"], t["y"]
        for c in cards:
            bx1, by1, bx2, by2 = c["box"]
            if bx1 <= tx <= bx2 and by1 <= ty <= by2:
                tb1, tb2, tb3, tb4 = t["box"]
                if tb1 < bx1 - 2.0 or tb3 > bx2 + 2.0:
                    errors.append(
                        f"text {t['text']!r} (est. width {tb3 - tb1:.1f}px) overflows card '{c['id']}' horizontally"
                    )
                if tb2 < by1 - 2.0 or tb4 > by2 + 4.0:
                    errors.append(f"text {t['text']!r} overflows card '{c['id']}' vertically")
                break

    # Text-on-text overlap check
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            a, b = texts[i], texts[j]
            if boxes_overlap(a["box"], b["box"], margin=3.0):
                errors.append(f"overlapping text labels: {a['text']!r} collides with {b['text']!r}")

    # Aspect ratio & optional whiteboard compatibility checks
    aspect_ratio = round(vw / vh, 2) if (vb is not None and vh > 0) else None
    if aspect_ratio is not None and check_ratio:
        if aspect_ratio < min_ratio or aspect_ratio > max_ratio:
            warnings.append(
                f"aspect ratio imbalance: W/H={aspect_ratio:.2f} outside [{min_ratio:.2f}, {max_ratio:.2f}] "
                "(target ~1.70-1.85 for 16:9 embedded viewports to avoid wide blank margins)"
            )
    if whiteboard_compat:
        for issue in whiteboard_issues:
            warnings.append(issue)
        if backdrop_rects:
            warnings.append(
                f"full-canvas backdrop rect(s) {backdrop_rects} found; omit outer background rect for transparent whiteboard embeds"
            )

    # Density warnings
    if len(cards) > 12:
        warnings.append(f"high card density: {len(cards)} primary cards (> 12); consider splitting into two diagrams")
    if len(groups) > 4:
        warnings.append(f"many group containers: {len(groups)} (> 4); consider simplifying domain boundaries")

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "viewBox": list(vb) if vb else None,
            "aspect_ratio": aspect_ratio,
            "cards": len(cards),
            "groups": len(groups),
            "texts": len(texts),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a standalone custom SVG technical diagram.")
    parser.add_argument("svg", type=Path, help="Path to .svg file")
    parser.add_argument("--strict", action="store_true", help="Treat warnings as failures")
    parser.add_argument("--whiteboard-compat", action="store_true", help="Warn on whiteboard-incompatible features and full-canvas backdrop rects")
    parser.add_argument("--allow-any-ratio", action="store_true", help="Skip aspect-ratio balance warnings")
    parser.add_argument("--min-ratio", type=float, default=1.25, help="Minimum recommended W/H ratio (default: 1.25)")
    parser.add_argument("--max-ratio", type=float, default=2.25, help="Maximum recommended W/H ratio (default: 2.25)")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    if not args.svg.is_file():
        report = {
            "passed": False,
            "errors": [f"file not found: {args.svg}"],
            "warnings": [],
            "stats": {},
        }
    else:
        report = validate_svg_text(
            args.svg.read_text(encoding="utf-8"),
            whiteboard_compat=args.whiteboard_compat,
            check_ratio=not args.allow_any_ratio,
            min_ratio=args.min_ratio,
            max_ratio=args.max_ratio,
        )

    passed = report["passed"] and (not args.strict or len(report["warnings"]) == 0)
    report["passed"] = passed

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        st = report.get("stats", {})
        print(
            f"SVG: {args.svg} | cards={st.get('cards', 0)} groups={st.get('groups', 0)} "
            f"texts={st.get('texts', 0)} viewBox={st.get('viewBox')}"
        )
        for w in report["warnings"]:
            print(f"  [WARN] {w}")
        for e in report["errors"]:
            print(f"  [FAIL] {e}")
        print(f"RESULT: {'PASS' if passed else 'FAIL'}")

    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
