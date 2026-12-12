#!/usr/bin/env python3
"""Verified embedded-ICC inspection and relative-colorimetric sRGB conversion."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageCms


@dataclass(frozen=True)
class ColorContext:
    status: str
    reference_icc_sha256: str | None
    actual_icc_sha256: str | None
    reference_normalized: np.ndarray | None
    actual_normalized: np.ndarray | None
    normalization_id: str | None
    error: str | None

    @property
    def mismatch(self) -> bool:
        return bool(self.reference_icc_sha256 and self.actual_icc_sha256 and self.reference_icc_sha256 != self.actual_icc_sha256)


def _read(path: Path) -> tuple[Image.Image, bytes | None]:
    image = Image.open(path.expanduser().resolve())
    image.load()
    icc = image.info.get("icc_profile")
    return image.convert("RGB"), bytes(icc) if icc else None


def _convert(image: Image.Image, icc: bytes) -> np.ndarray:
    source = ImageCms.ImageCmsProfile(io.BytesIO(icc))
    target = ImageCms.createProfile("sRGB")
    converted = ImageCms.profileToProfile(
        image, source, target, renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
        outputMode="RGB",
    )
    return cv2.cvtColor(np.asarray(converted), cv2.COLOR_RGB2BGR)


def inspect_color_context(reference: Path, actual: Path, *, verified_mismatch: bool = False) -> ColorContext:
    try:
        ref_image, ref_icc = _read(reference)
        act_image, act_icc = _read(actual)
    except Exception as error:
        return ColorContext("conversion_error" if verified_mismatch else "unknown", None, None, None, None, None, str(error))
    ref_hash = hashlib.sha256(ref_icc).hexdigest() if ref_icc else None
    act_hash = hashlib.sha256(act_icc).hexdigest() if act_icc else None
    if not ref_icc or not act_icc:
        status = "conversion_error" if verified_mismatch else "unknown"
        return ColorContext(status, ref_hash, act_hash, None, None, None, "embedded_icc_missing" if verified_mismatch else None)
    try:
        ref_normalized, act_normalized = _convert(ref_image, ref_icc), _convert(act_image, act_icc)
    except Exception as error:
        return ColorContext("conversion_error", ref_hash, act_hash, None, None, None, str(error))
    return ColorContext(
        "normalized", ref_hash, act_hash, ref_normalized, act_normalized,
        "icc_to_srgb_v1", None,
    )


def color_capture_audit(context: ColorContext) -> dict[str, Any]:
    return {
        "status": context.status,
        "reference_icc_sha256": context.reference_icc_sha256,
        "actual_icc_sha256": context.actual_icc_sha256,
        "normalization_id": context.normalization_id,
        "error": context.error,
    }
