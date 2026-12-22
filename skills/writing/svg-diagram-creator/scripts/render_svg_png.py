#!/usr/bin/env python3
"""Offline local PNG rasterizer for standalone SVG diagrams (for visual self-check and platform embedding)."""

from __future__ import annotations

import argparse
import base64
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from verify_svg import validate_svg_text

NUMBER_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)")


def extract_dimensions(svg_text: str) -> tuple[int, int]:
    root = ET.fromstring(svg_text)
    vb = root.attrib.get("viewBox")
    if vb:
        nums = [float(x) for x in NUMBER_RE.findall(vb)]
        if len(nums) == 4 and nums[2] > 0 and nums[3] > 0:
            return max(160, math.ceil(nums[2])), max(120, math.ceil(nums[3]))
    w_m = NUMBER_RE.match(root.attrib.get("width", ""))
    h_m = NUMBER_RE.match(root.attrib.get("height", ""))
    w = max(160, math.ceil(float(w_m.group(0)))) if w_m else 960
    h = max(120, math.ceil(float(h_m.group(0)))) if h_m else 480
    return w, h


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
    parser = argparse.ArgumentParser(description="Rasterize a standalone SVG diagram offline to high-DPI PNG.")
    parser.add_argument("svg", type=Path, help="Input .svg file")
    parser.add_argument("--png", type=Path, default=None, help="Output .png path (defaults to <svg>.png)")
    parser.add_argument("--scale", type=float, default=2.0, help="Device scale factor (default: 2.0)")
    parser.add_argument("--require-png", action="store_true", help="Exit non-zero if no local rasterizer is available")
    parser.add_argument("--json", action="store_true", help="Output JSON receipt")
    args = parser.parse_args()

    if not args.svg.is_file():
        print(f"Error: file not found: {args.svg}", file=sys.stderr)
        return 1

    svg_text = args.svg.read_text(encoding="utf-8")
    report = validate_svg_text(svg_text)
    if not report["passed"]:
        print(json.dumps(report, ensure_ascii=False), file=sys.stderr)
        return 1
    width, height = extract_dimensions(svg_text)
    png_out = args.png or args.svg.with_suffix(".png")
    if png_out.resolve() == args.svg.resolve():
        parser.error("PNG output must differ from the input")
    png_status, png_engine = rasterize_svg_to_png(svg_text, width, height, png_out, scale=args.scale)

    receipt = {
        "svg": str(args.svg),
        "png": str(png_out) if png_status == "ok" else None,
        "png_status": png_status,
        "png_engine": png_engine,
        "width": width,
        "height": height,
        "scale": args.scale,
    }

    if args.json:
        print(json.dumps(receipt, ensure_ascii=False, indent=2))
    else:
        print(f"SVG: {args.svg} ({width}x{height}) -> PNG status: {png_status} ({png_engine})")

    if args.require_png and png_status != "ok":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
