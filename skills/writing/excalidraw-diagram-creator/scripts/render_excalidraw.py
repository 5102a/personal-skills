#!/usr/bin/env python3
"""Offline local renderer for Excalidraw v2 JSON scenes (pure-Python hand-drawn SVG + optional PNG)."""

from __future__ import annotations

import argparse
import base64
import html
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from verify_excalidraw import validate_scene
from typing import Any


class _Rng:
    """Deterministic LCG PRNG seeded per element for reproducible sketchy strokes."""

    def __init__(self, seed: int) -> None:
        self.state = (int(seed) & 0xFFFFFFFF) or 1337

    def next(self) -> float:
        self.state = (1664525 * self.state + 1013904223) & 0xFFFFFFFF
        return self.state / 0xFFFFFFFF

    def jitter(self, amount: float) -> float:
        return (self.next() - 0.5) * 2.0 * amount


def _font_family(code: Any) -> str:
    if code == 1:
        return "'Chalkboard SE', 'Comic Sans MS', 'Marker Felt', 'PingFang SC', 'Hiragino Sans GB', cursive"
    if code == 3:
        return "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'PingFang SC', monospace"
    return "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Hiragino Sans GB', sans-serif"


def _dash_attr(stroke_style: str, stroke_width: float) -> str:
    if stroke_style == "dashed":
        return f' stroke-dasharray="{max(6.0, stroke_width * 4):.1f} {max(4.0, stroke_width * 2.8):.1f}"'
    if stroke_style == "dotted":
        return f' stroke-dasharray="{max(1.5, stroke_width):.1f} {max(4.0, stroke_width * 2.4):.1f}"'
    return ""


def _sketch_segment(x1: float, y1: float, x2: float, y2: float, rng: _Rng, roughness: float) -> str:
    if roughness <= 0:
        return f"M {x1:.1f} {y1:.1f} L {x2:.1f} {y2:.1f}"
    r = min(roughness, 2.5)
    mx = (x1 + x2) / 2.0 + rng.jitter(1.5 * r)
    my = (y1 + y2) / 2.0 + rng.jitter(1.5 * r)
    p1 = (
        f"M {x1 + rng.jitter(0.7 * r):.1f} {y1 + rng.jitter(0.7 * r):.1f} "
        f"Q {mx:.1f} {my:.1f} "
        f"{x2 + rng.jitter(0.7 * r):.1f} {y2 + rng.jitter(0.7 * r):.1f}"
    )
    p2 = (
        f"M {x1 + rng.jitter(0.8 * r):.1f} {y1 + rng.jitter(0.8 * r):.1f} "
        f"Q {mx + rng.jitter(0.9 * r):.1f} {my + rng.jitter(0.9 * r):.1f} "
        f"{x2 + rng.jitter(0.8 * r):.1f} {y2 + rng.jitter(0.8 * r):.1f}"
    )
    return f"{p1} {p2}"


def _hachure_lines(x: float, y: float, w: float, h: float, step: float = 10.0, cross: bool = False) -> str:
    parts: list[str] = []
    d = -h
    while d < w:
        x1 = max(x, x + d)
        y1 = max(y, y + (x1 - (x + d)))
        x2 = min(x + w, x + d + h)
        y2 = min(y + h, y + (x2 - (x + d)))
        if x2 > x1 + 1.0 and y2 > y1 + 1.0:
            parts.append(f"M {x1:.1f} {y1:.1f} L {x2:.1f} {y2:.1f}")
        d += step
    if cross:
        d = -h
        while d < w:
            x1 = max(x, x + d)
            y1 = min(y + h, y + h - (x1 - (x + d)))
            x2 = min(x + w, x + d + h)
            y2 = max(y, y + h - (x2 - (x + d)))
            if x2 > x1 + 1.0 and y1 > y2 + 1.0:
                parts.append(f"M {x1:.1f} {y1:.1f} L {x2:.1f} {y2:.1f}")
            d += step
    return " ".join(parts)


def _compute_bounds(elements: list[dict[str, Any]]) -> tuple[float, float, float, float]:
    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")

    for el in elements:
        x = float(el.get("x", 0.0))
        y = float(el.get("y", 0.0))
        w = float(el.get("width", 0.0))
        h = float(el.get("height", 0.0))
        el_type = el.get("type")

        if el_type in ("arrow", "line") and isinstance(el.get("points"), list) and el["points"]:
            for px, py in el["points"]:
                ax = x + float(px)
                ay = y + float(py)
                min_x = min(min_x, ax - 10.0)
                min_y = min(min_y, ay - 10.0)
                max_x = max(max_x, ax + 10.0)
                max_y = max(max_y, ay + 10.0)
        else:
            x1, x2 = (x, x + w) if w >= 0 else (x + w, x)
            y1, y2 = (y, y + h) if h >= 0 else (y + h, y)
            min_x = min(min_x, x1)
            min_y = min(min_y, y1)
            max_x = max(max_x, x2)
            max_y = max(max_y, y2)

    if not math.isfinite(min_x):
        return 0.0, 0.0, 640.0, 360.0
    return min_x, min_y, max_x, max_y


def _render_shape_fill(
    clip_id: str,
    clip_shape: str,
    x: float,
    y: float,
    w: float,
    h: float,
    bg: str,
    fill_style: str,
    opacity: float,
    defs: list[str],
) -> str:
    if not bg or bg == "transparent":
        return ""
    if fill_style in ("hachure", "cross-hatch"):
        defs.append(f'<clipPath id="{clip_id}">{clip_shape}</clipPath>')
        lines = _hachure_lines(x, y, w, h, step=10.5, cross=(fill_style == "cross-hatch"))
        base_opacity = opacity * 0.42
        hatch_opacity = opacity * 0.62
        return (
            f'<g clip-path="url(#{clip_id})">'
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{html.escape(bg)}" opacity="{base_opacity:.2f}" />'
            f'<path d="{lines}" stroke="{html.escape(bg)}" stroke-width="2.4" fill="none" opacity="{hatch_opacity:.2f}" />'
            f"</g>"
        )
    return clip_shape.replace("/>", f' fill="{html.escape(bg)}" opacity="{opacity:.2f}" />')


def _render_rectangle(el: dict[str, Any], defs: list[str], idx: int) -> str:
    x = float(el["x"])
    y = float(el["y"])
    w = float(el["width"])
    h = float(el["height"])
    if w < 0:
        x, w = x + w, -w
    if h < 0:
        y, h = y + h, -h
    stroke = html.escape(str(el.get("strokeColor", "#1e1e1e")))
    bg = str(el.get("backgroundColor", "transparent"))
    fill_style = str(el.get("fillStyle", "hachure"))
    sw = float(el.get("strokeWidth", 2))
    sstyle = str(el.get("strokeStyle", "solid"))
    roughness = float(el.get("roughness", 1))
    opacity = float(el.get("opacity", 100)) / 100.0
    rx = min(14.0, min(w, h) * 0.18) if el.get("roundness") else 0.0

    clip_shape = f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx:.1f}" />'
    fill_svg = _render_shape_fill(f"clip-{idx}", clip_shape, x, y, w, h, bg, fill_style, opacity, defs)
    dash = _dash_attr(sstyle, sw)

    if roughness <= 0 or rx >= 8.0 and sstyle != "solid":
        stroke_svg = (
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx:.1f}" '
            f'fill="none" stroke="{stroke}" stroke-width="{sw:.1f}" opacity="{opacity:.2f}"{dash} />'
        )
        return fill_svg + stroke_svg

    rng = _Rng(int(el.get("seed", idx + 1)))
    r = min(rx, 10.0)
    # Four slightly wobbly sides with gentle rounded corner arcs
    d_parts = [
        _sketch_segment(x + r, y, x + w - r, y, rng, roughness),
        _sketch_segment(x + w, y + r, x + w, y + h - r, rng, roughness),
        _sketch_segment(x + w - r, y + h, x + r, y + h, rng, roughness),
        _sketch_segment(x, y + h - r, x, y + r, rng, roughness),
    ]
    if r > 0.5:
        d_parts.extend([
            f"M {x + w - r:.1f} {y:.1f} Q {x + w:.1f} {y:.1f} {x + w:.1f} {y + r:.1f}",
            f"M {x + w:.1f} {y + h - r:.1f} Q {x + w:.1f} {y + h:.1f} {x + w - r:.1f} {y + h:.1f}",
            f"M {x + r:.1f} {y + h:.1f} Q {x:.1f} {y + h:.1f} {x:.1f} {y + h - r:.1f}",
            f"M {x:.1f} {y + r:.1f} Q {x:.1f} {y:.1f} {x + r:.1f} {y:.1f}",
        ])
    stroke_svg = (
        f'<path d="{" ".join(d_parts)}" fill="none" stroke="{stroke}" '
        f'stroke-width="{sw:.1f}" stroke-linecap="round" stroke-linejoin="round" '
        f'opacity="{opacity:.2f}"{dash} />'
    )
    return fill_svg + stroke_svg


def _render_ellipse(el: dict[str, Any], defs: list[str], idx: int) -> str:
    x = float(el["x"])
    y = float(el["y"])
    w = abs(float(el["width"]))
    h = abs(float(el["height"]))
    cx = x + w / 2.0
    cy = y + h / 2.0
    rx = w / 2.0
    ry = h / 2.0
    stroke = html.escape(str(el.get("strokeColor", "#1e1e1e")))
    bg = str(el.get("backgroundColor", "transparent"))
    fill_style = str(el.get("fillStyle", "hachure"))
    sw = float(el.get("strokeWidth", 2))
    sstyle = str(el.get("strokeStyle", "solid"))
    roughness = float(el.get("roughness", 1))
    opacity = float(el.get("opacity", 100)) / 100.0
    dash = _dash_attr(sstyle, sw)

    clip_shape = f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" />'
    fill_svg = _render_shape_fill(f"clip-{idx}", clip_shape, x, y, w, h, bg, fill_style, opacity, defs)
    rng = _Rng(int(el.get("seed", idx + 1)))
    s1 = (
        f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" '
        f'fill="none" stroke="{stroke}" stroke-width="{sw:.1f}" opacity="{opacity:.2f}"{dash} />'
    )
    if roughness > 0:
        s2 = (
            f'<ellipse cx="{cx + rng.jitter(1.1):.1f}" cy="{cy + rng.jitter(1.1):.1f}" '
            f'rx="{max(1.0, rx + rng.jitter(1.2)):.1f}" ry="{max(1.0, ry + rng.jitter(1.2)):.1f}" '
            f'fill="none" stroke="{stroke}" stroke-width="{max(1.0, sw * 0.72):.1f}" '
            f'opacity="{opacity * 0.72:.2f}"{dash} />'
        )
        return fill_svg + s1 + s2
    return fill_svg + s1


def _render_diamond(el: dict[str, Any], defs: list[str], idx: int) -> str:
    x = float(el["x"])
    y = float(el["y"])
    w = abs(float(el["width"]))
    h = abs(float(el["height"]))
    pts = [
        (x + w / 2.0, y),
        (x + w, y + h / 2.0),
        (x + w / 2.0, y + h),
        (x, y + h / 2.0),
    ]
    stroke = html.escape(str(el.get("strokeColor", "#1e1e1e")))
    bg = str(el.get("backgroundColor", "transparent"))
    fill_style = str(el.get("fillStyle", "hachure"))
    sw = float(el.get("strokeWidth", 2))
    sstyle = str(el.get("strokeStyle", "solid"))
    roughness = float(el.get("roughness", 1))
    opacity = float(el.get("opacity", 100)) / 100.0
    dash = _dash_attr(sstyle, sw)

    pts_str = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
    clip_shape = f'<polygon points="{pts_str}" />'
    fill_svg = _render_shape_fill(f"clip-{idx}", clip_shape, x, y, w, h, bg, fill_style, opacity, defs)
    rng = _Rng(int(el.get("seed", idx + 1)))
    segs = [
        _sketch_segment(pts[i][0], pts[i][1], pts[(i + 1) % 4][0], pts[(i + 1) % 4][1], rng, roughness)
        for i in range(4)
    ]
    stroke_svg = (
        f'<path d="{" ".join(segs)}" fill="none" stroke="{stroke}" stroke-width="{sw:.1f}" '
        f'stroke-linecap="round" stroke-linejoin="round" opacity="{opacity:.2f}"{dash} />'
    )
    return fill_svg + stroke_svg


def _arrowhead_path(from_pt: tuple[float, float], to_pt: tuple[float, float], kind: str, rng: _Rng, roughness: float) -> str:
    if not kind or kind == "none":
        return ""
    angle = math.atan2(to_pt[1] - from_pt[1], to_pt[0] - from_pt[0])
    length = 12.0
    spread = math.pi * 0.82
    hx1 = to_pt[0] + math.cos(angle + spread) * length
    hy1 = to_pt[1] + math.sin(angle + spread) * length
    hx2 = to_pt[0] + math.cos(angle - spread) * length
    hy2 = to_pt[1] + math.sin(angle - spread) * length
    if kind == "bar":
        p_angle = angle + math.pi / 2.0
        bx1 = to_pt[0] + math.cos(p_angle) * 7.0
        by1 = to_pt[1] + math.sin(p_angle) * 7.0
        bx2 = to_pt[0] - math.cos(p_angle) * 7.0
        by2 = to_pt[1] - math.sin(p_angle) * 7.0
        return _sketch_segment(bx1, by1, bx2, by2, rng, roughness * 0.5)
    return (
        _sketch_segment(to_pt[0], to_pt[1], hx1, hy1, rng, roughness * 0.4)
        + " "
        + _sketch_segment(to_pt[0], to_pt[1], hx2, hy2, rng, roughness * 0.4)
    )


def _render_linear(el: dict[str, Any], idx: int) -> str:
    pts = el.get("points") or []
    if len(pts) < 2:
        return ""
    ox = float(el["x"])
    oy = float(el["y"])
    abs_pts = [(ox + float(px), oy + float(py)) for px, py in pts]
    stroke = html.escape(str(el.get("strokeColor", "#343a40")))
    sw = float(el.get("strokeWidth", 2))
    sstyle = str(el.get("strokeStyle", "solid"))
    roughness = float(el.get("roughness", 1))
    opacity = float(el.get("opacity", 100)) / 100.0
    dash = _dash_attr(sstyle, sw)
    rng = _Rng(int(el.get("seed", idx + 1)))

    segs = [
        _sketch_segment(abs_pts[i][0], abs_pts[i][1], abs_pts[i + 1][0], abs_pts[i + 1][1], rng, roughness * 0.75)
        for i in range(len(abs_pts) - 1)
    ]
    out = [
        f'<path d="{" ".join(segs)}" fill="none" stroke="{stroke}" stroke-width="{sw:.1f}" '
        f'stroke-linecap="round" stroke-linejoin="round" opacity="{opacity:.2f}"{dash} />'
    ]
    if el.get("type") == "arrow":
        end_head = el.get("endArrowhead")
        start_head = el.get("startArrowhead")
        if end_head:
            hd = _arrowhead_path(abs_pts[-2], abs_pts[-1], str(end_head), rng, roughness)
            if hd:
                out.append(
                    f'<path d="{hd}" fill="none" stroke="{stroke}" stroke-width="{sw:.1f}" '
                    f'stroke-linecap="round" opacity="{opacity:.2f}" />'
                )
        if start_head:
            hd = _arrowhead_path(abs_pts[1], abs_pts[0], str(start_head), rng, roughness)
            if hd:
                out.append(
                    f'<path d="{hd}" fill="none" stroke="{stroke}" stroke-width="{sw:.1f}" '
                    f'stroke-linecap="round" opacity="{opacity:.2f}" />'
                )
    return "".join(out)


def _render_text(el: dict[str, Any], by_id: dict[str, dict[str, Any]], bg_color: str) -> str:
    text = str(el.get("text", ""))
    if not text:
        return ""
    lines = text.splitlines()
    font_size = float(el.get("fontSize", 16))
    line_height = float(el.get("lineHeight", 1.25))
    line_px = font_size * line_height
    color = html.escape(str(el.get("strokeColor", "#1e1e1e")))
    opacity = float(el.get("opacity", 100)) / 100.0
    align = str(el.get("textAlign", "left"))
    valign = str(el.get("verticalAlign", "top"))
    font = html.escape(_font_family(el.get("fontFamily", 2)))

    cid = el.get("containerId")
    container = by_id.get(cid) if isinstance(cid, str) else None

    if container and container.get("type") in ("rectangle", "ellipse", "diamond"):
        cx = float(container["x"])
        cy = float(container["y"])
        cw = abs(float(container["width"]))
        ch = abs(float(container["height"]))
        anchor = "middle" if align == "center" else ("end" if align == "right" else "start")
        tx = cx + cw / 2.0 if anchor == "middle" else (cx + cw - 12.0 if anchor == "end" else cx + 12.0)
        block_h = len(lines) * line_px
        if valign == "middle":
            start_y = cy + (ch - block_h) / 2.0 + font_size * 0.86
        elif valign == "bottom":
            start_y = cy + ch - block_h - 8.0 + font_size * 0.86
        else:
            start_y = cy + 12.0 + font_size * 0.86
        halo_attr = ""
    else:
        x = float(el["x"])
        y = float(el["y"])
        w = abs(float(el.get("width", 0.0)))
        h = abs(float(el.get("height", 0.0)))
        anchor = "middle" if align == "center" else ("end" if align == "right" else "start")
        tx = x + w / 2.0 if anchor == "middle" else (x + w if anchor == "end" else x)
        block_h = len(lines) * line_px
        if valign == "middle" and h > 0:
            start_y = y + (h - block_h) / 2.0 + font_size * 0.86
        else:
            start_y = y + font_size * 0.86
        halo_attr = ""
        if container and container.get("type") == "arrow":
            halo_attr = f' stroke="{html.escape(bg_color)}" stroke-width="4" stroke-linejoin="round" paint-order="stroke"'

    tspans = []
    for i, line in enumerate(lines):
        ly = start_y + i * line_px
        weight = "600" if (i == 0 and len(lines) > 1 and container and container.get("type") != "arrow") else "400"
        line_color = color if (i == 0 or not container or container.get("type") == "arrow") else "#495057"
        line_size = font_size if (i == 0 or not container or container.get("type") == "arrow") else max(12.0, font_size - 2.0)
        tspans.append(
            f'<text x="{tx:.1f}" y="{ly:.1f}" text-anchor="{anchor}" '
            f'font-family="{font}" font-size="{line_size:.1f}" font-weight="{weight}" '
            f'fill="{line_color}" opacity="{opacity:.2f}"{halo_attr}>{html.escape(line)}</text>'
        )
    return "".join(tspans)


def render_svg(scene: dict[str, Any], padding: float = 40.0, show_grid: bool = False) -> tuple[str, int, int]:
    elements = [el for el in scene.get("elements", []) if isinstance(el, dict) and not el.get("isDeleted")]
    by_id = {el["id"]: el for el in elements if isinstance(el.get("id"), str)}
    bg_color = str((scene.get("appState") or {}).get("viewBackgroundColor") or "#ffffff")

    min_x, min_y, max_x, max_y = _compute_bounds(elements)
    vb_x = math.floor(min_x - padding)
    vb_y = math.floor(min_y - padding)
    vb_w = max(240, math.ceil((max_x - min_x) + padding * 2.0))
    vb_h = max(160, math.ceil((max_y - min_y) + padding * 2.0))

    defs: list[str] = []
    body: list[str] = []

    if show_grid:
        defs.append(
            '<pattern id="ex-dot-grid" width="20" height="20" patternUnits="userSpaceOnUse">'
            '<circle cx="2" cy="2" r="1" fill="#e5e7eb" />'
            "</pattern>"
        )

    for idx, el in enumerate(elements):
        el_type = el.get("type")
        if el_type == "rectangle":
            body.append(_render_rectangle(el, defs, idx))
        elif el_type == "ellipse":
            body.append(_render_ellipse(el, defs, idx))
        elif el_type == "diamond":
            body.append(_render_diamond(el, defs, idx))
        elif el_type in ("arrow", "line"):
            body.append(_render_linear(el, idx))
        elif el_type == "text":
            body.append(_render_text(el, by_id, bg_color))
        else:
            raise ValueError(f"unsupported preview element: {el_type}")

    grid_rect = (
        f'<rect x="{vb_x}" y="{vb_y}" width="{vb_w}" height="{vb_h}" fill="url(#ex-dot-grid)" />'
        if show_grid
        else ""
    )
    defs_block = f"<defs>{''.join(defs)}</defs>" if defs else ""
    svg = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb_x} {vb_y} {vb_w} {vb_h}" '
        f'width="{vb_w}" height="{vb_h}">\n'
        f"{defs_block}\n"
        f'<rect x="{vb_x}" y="{vb_y}" width="{vb_w}" height="{vb_h}" fill="{html.escape(bg_color)}" />\n'
        f"{grid_rect}\n"
        f"{''.join(body)}\n"
        f"</svg>\n"
    )
    return svg, vb_w, vb_h


def _find_chrome_binary() -> str | None:
    candidates = [
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ]
    for path in candidates:
        if path and Path(path).is_file():
            return path
    return None


def rasterize_svg_to_png(svg_content: str, width: int, height: int, png_path: Path, scale: float = 2.0) -> tuple[str, str]:
    """Rasterize SVG offline using local Playwright, headless Chrome, or rsvg-convert."""
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("scale must be positive and finite")
    png_path.parent.mkdir(parents=True, exist_ok=True)
    rsvg = shutil.which("rsvg-convert")
    if rsvg:
        result = subprocess.run(
            [rsvg, "-w", str(round(width * scale)), "-h", str(round(height * scale))],
            input=svg_content.encode(), capture_output=True, timeout=30, check=True,
        )
        png_path.write_bytes(result.stdout)
        return "ok", "rsvg-convert"

    # Image mode keeps SVG markup out of the browser's active document.
    encoded = base64.b64encode(svg_content.encode()).decode("ascii")
    page_html = (
        '<meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;; img-src data:">'
        f'<body marginwidth="0" marginheight="0"><img width="{width}" height="{height}" '
        f'src="data:image/svg+xml;base64,{encoded}"></body>'
    )
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        pass
    else:
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                try:
                    page = browser.new_page(
                        viewport={"width": width, "height": height},
                        device_scale_factor=scale, offline=True, java_script_enabled=False,
                    )
                    page.set_content(page_html, wait_until="load")
                    page.screenshot(path=str(png_path))
                finally:
                    browser.close()
            return "ok", "playwright"
        except Error:
            pass

    chrome = _find_chrome_binary()
    if not chrome:
        return "skipped", "no local rasterizer found"
    with tempfile.TemporaryDirectory() as tmpdir:
        page_path = Path(tmpdir) / "diagram.html"
        output = Path(tmpdir) / "preview.png"
        page_path.write_text(page_html, encoding="utf-8")
        subprocess.run([
            chrome, "--headless=new", "--disable-background-networking", "--hide-scrollbars",
            f"--user-data-dir={tmpdir}/profile", f"--force-device-scale-factor={scale}",
            f"--window-size={width},{height}", f"--screenshot={output}", page_path.as_uri(),
        ], capture_output=True, timeout=30, check=True)
        png_path.write_bytes(output.read_bytes())
    return "ok", Path(chrome).name


def main() -> int:
    parser = argparse.ArgumentParser(description="Render an Excalidraw v2 scene offline to SVG and optional PNG.")
    parser.add_argument("scene", type=Path, help="Input .excalidraw file")
    parser.add_argument("--svg", type=Path, default=None, help="Output .svg path (defaults to <scene>.svg)")
    parser.add_argument("--png", type=Path, default=None, help="Optional output .png path")
    parser.add_argument("--scale", type=float, default=2.0, help="PNG device scale factor (default: 2.0)")
    parser.add_argument("--padding", type=float, default=40.0, help="Canvas padding in px (default: 40)")
    parser.add_argument("--grid", action="store_true", help="Draw subtle whiteboard dot grid")
    parser.add_argument("--require-png", action="store_true", help="Exit non-zero if PNG rasterization is unavailable")
    parser.add_argument("--json", action="store_true", help="Output JSON receipt")
    args = parser.parse_args()

    if not args.scene.is_file():
        print(f"Error: file not found: {args.scene}", file=sys.stderr)
        return 1

    if args.require_png and not args.png:
        parser.error("--require-png needs --png")
    try:
        scene = json.loads(args.scene.read_text(encoding="utf-8"))
    except ValueError as exc:
        parser.error(str(exc))
    report = validate_scene(scene)
    if not report["passed"]:
        print(json.dumps(report, ensure_ascii=False), file=sys.stderr)
        return 1
    svg_content, width, height = render_svg(scene, padding=args.padding, show_grid=args.grid)

    svg_out = args.svg or args.scene.with_suffix(".svg")
    if svg_out.resolve() == args.scene.resolve() or (
        args.png and args.png.resolve() in (args.scene.resolve(), svg_out.resolve())
    ):
        parser.error("input and output paths must be distinct")
    svg_out.parent.mkdir(parents=True, exist_ok=True)
    svg_out.write_text(svg_content, encoding="utf-8")

    png_status = "not_requested"
    png_engine = ""
    png_out_str = None
    if args.png is not None:
        png_status, png_engine = rasterize_svg_to_png(svg_content, width, height, args.png, scale=args.scale)
        png_out_str = str(args.png) if png_status == "ok" else None

    receipt = {
        "scene": str(args.scene),
        "svg": str(svg_out),
        "png": png_out_str,
        "png_status": png_status,
        "png_engine": png_engine,
        "width": width,
        "height": height,
    }

    if args.json:
        print(json.dumps(receipt, ensure_ascii=False, indent=2))
    else:
        print(f"SVG written: {svg_out} ({width}x{height})")
        if args.png is not None:
            print(f"PNG status: {png_status} ({png_engine})")

    if args.require_png and png_status != "ok":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
