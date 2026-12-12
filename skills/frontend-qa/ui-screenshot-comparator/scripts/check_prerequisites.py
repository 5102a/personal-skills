#!/usr/bin/env python3
"""Check prerequisites for deterministic UI screenshot comparison."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
from pathlib import Path
from typing import Any


REQUIRED_MODULES = {
    "numpy": "numpy",
    "cv2": "opencv-python-headless",
    "skimage": "scikit-image",
    "scipy": "scipy",
    "PIL": "Pillow",
}


def configure_cli_threads() -> None:
    """Avoid reserving two machine-wide OpenBLAS pools for a short Windows CLI."""
    settings = ("OPENBLAS_NUM_THREADS", "OPENBLAS_DEFAULT_NUM_THREADS", "GOTO_NUM_THREADS", "OMP_NUM_THREADS")
    if sys.platform == "win32" and not any(name in os.environ for name in settings):
        os.environ["OPENBLAS_NUM_THREADS"] = "1"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--actual", type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("ui-diff-result"))
    return parser.parse_args()


def module_status(module_name: str, package_name: str) -> dict[str, Any]:
    try:
        module = importlib.import_module(module_name)
    except Exception as error:  # Dependency imports may fail for binary reasons.
        return {
            "module": module_name,
            "package": package_name,
            "available": False,
            "error": f"{type(error).__name__}: {error}",
        }

    return {
        "module": module_name,
        "package": package_name,
        "available": True,
        "version": getattr(module, "__version__", "unknown"),
    }


def nearest_existing_parent(path: Path) -> Path:
    candidate = path.expanduser().resolve(strict=False)
    while not candidate.exists() and candidate != candidate.parent:
        candidate = candidate.parent
    return candidate


def basic_file_status(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"provided": False, "valid": False, "error": "path_not_provided"}

    resolved = path.expanduser().resolve(strict=False)
    status: dict[str, Any] = {
        "provided": True,
        "path": str(resolved),
        "exists": resolved.exists(),
        "is_file": resolved.is_file(),
        "readable": os.access(resolved, os.R_OK),
    }
    status["valid"] = bool(status["exists"] and status["is_file"] and status["readable"])
    if status["valid"]:
        status["bytes"] = resolved.stat().st_size
    return status


def decode_image(path: Path) -> dict[str, Any]:
    import cv2

    resolved = path.expanduser().resolve()
    image = cv2.imread(str(resolved), cv2.IMREAD_UNCHANGED)
    if image is None:
        return {"decoded": False, "error": "image_decode_failed"}

    height, width = image.shape[:2]
    channels = 1 if image.ndim == 2 else image.shape[2]
    return {
        "decoded": True,
        "width": int(width),
        "height": int(height),
        "channels": int(channels),
        "dtype": str(image.dtype),
    }


def main() -> int:
    args = parse_args()
    dependencies = [
        module_status(module, package)
        for module, package in REQUIRED_MODULES.items()
    ]
    dependencies_ok = all(item["available"] for item in dependencies)

    reference = basic_file_status(args.reference)
    actual = basic_file_status(args.actual)
    inputs_ok = reference["valid"] and actual["valid"]

    if dependencies_ok and inputs_ok:
        reference.update(decode_image(args.reference))
        actual.update(decode_image(args.actual))
        inputs_ok = bool(reference["decoded"] and actual["decoded"])

    dimensions_match = None
    channel_layout_match = None
    alignment_required = None
    if dependencies_ok and inputs_ok:
        dimensions_match = (
            reference["width"],
            reference["height"],
        ) == (
            actual["width"],
            actual["height"],
        )
        channel_layout_match = reference["channels"] == actual["channels"]
        alignment_required = not dimensions_match

    output_dir = args.output_dir.expanduser().resolve(strict=False)
    writable_parent = nearest_existing_parent(output_dir)
    output_status = {
        "path": str(output_dir),
        "exists": output_dir.exists(),
        "nearest_existing_parent": str(writable_parent),
        "writable": os.access(writable_parent, os.W_OK),
    }

    python_ok = sys.version_info >= (3, 10)
    passed = bool(python_ok and dependencies_ok and inputs_ok and output_status["writable"])
    requirements = Path(__file__).resolve().parent.parent / "requirements.txt"

    report = {
        "status": "pass" if passed else "fail",
        "python": {
            "executable": sys.executable,
            "version": sys.version.split()[0],
            "supported": python_ok,
        },
        "dependencies": dependencies,
        "reference": reference,
        "actual": actual,
        "dimensions_match": dimensions_match,
        "channel_layout_match": channel_layout_match,
        "alignment_required": alignment_required,
        "comparison_mode": "direct" if dimensions_match else "auto-align-and-intersect",
        "output": output_status,
        "recommended_install_command": (
            f"{sys.executable} -m pip install -r {requirements}"
            if not dependencies_ok
            else None
        ),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if passed else 2


if __name__ == "__main__":
    configure_cli_threads()
    raise SystemExit(main())
