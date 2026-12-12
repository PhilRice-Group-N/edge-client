"""Capture QC port and the adapter for the pinned grainvision_core gate (EDGE-M1-04 #7).

The edge owns no QC math or thresholds (ADR-3): ``CoreCaptureQc`` decodes a pair and calls
``grainvision_core.qc.evaluate_capture_qc``, then maps the result the way api-server's
``app/core_adapter/grainvision_qc.py`` does, so device and server QC agree.
"""

from dataclasses import dataclass
from typing import Any, Literal, Protocol

import cv2
import grainvision_core
import numpy as np
from grainvision_core.qc import evaluate_capture_qc

QcStatus = Literal["passed", "failed", "flagged"]

# Owned by ai-model, not the edge: these are the core's own defaults, passed explicitly so the
# report records what ran. tests/test_qc.py fails if they ever drift from the core's defaults.
# Provisional until ai-model#3 approves GV-AI-01.
THRESHOLDS = {
    "min_laplacian_var": 12.0,
    "max_clipped_high_frac": 0.25,
    "max_clipped_low_frac": 0.98,
}


@dataclass(frozen=True)
class QcResult:
    status: QcStatus
    causes: tuple[str, ...]
    report: dict[str, Any]  # stored as ImagePair.qc_flags


class CaptureQcFailed(Exception):
    """The pair failed Capture QC. Nothing was stored."""

    def __init__(self, result: QcResult) -> None:
        super().__init__(", ".join(result.causes))
        self.result = result


class CaptureQc(Protocol):
    def evaluate(self, rgb: bytes, nir: bytes, *, capture_source: str) -> QcResult: ...


def _decode(data: bytes, flags: int) -> np.ndarray | None:
    try:
        return cv2.imdecode(np.frombuffer(data, np.uint8), flags) if data else None
    except cv2.error:
        return None


def _is_svg(data: bytes) -> bool:
    return data.lstrip().startswith((b"<svg", b"<?xml"))


class CoreCaptureQc:
    """The genuine adapter: every pair the edge stores goes through this."""

    def evaluate(self, rgb: bytes, nir: bytes, *, capture_source: str) -> QcResult:
        report: dict[str, Any] = {
            "qc_engine": "grainvision_core",
            "core_version": grainvision_core.__version__,
            "core_function": "grainvision_core.qc.evaluate_capture_qc",
            "require_nir": True,
            "thresholds": {**THRESHOLDS, "status": "provisional"},
        }

        def done(status: QcStatus, causes: tuple[str, ...], **details: Any) -> QcResult:
            return QcResult(status, causes, {**report, **details, "causes": list(causes)})

        if _is_svg(rgb) and _is_svg(nir):
            # Synthetic SVG placeholders have no pixels to check: never a pass.
            return done("flagged", ("qc_not_evaluated", "synthetic_placeholder"), evaluated=False)
        # Neither flag applies EXIF orientation, like api-server's Pillow decode, so both
        # channels keep their stored shape. shortcut: IMREAD_COLOR reduces 16-bit RGB to 8 bits;
        # revisit if a capture source ever writes 16-bit RGB.
        rgb_bgr = _decode(rgb, cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
        nir_img = _decode(nir, cv2.IMREAD_UNCHANGED)
        # Empty bytes are a missing channel for the core to flag; undecodable bytes fail here.
        channels = (("rgb", rgb, rgb_bgr), ("nir", nir, nir_img))
        bad = tuple(f"{name}_undecodable" for name, data, img in channels if data and img is None)
        if bad:
            return done("failed", bad, evaluated=False)
        # As api-server: replayed JPEG is lossy archival data, so a pass becomes flagged.
        lossy = capture_source == "dataset_replay" and any(
            data.startswith(b"\xff\xd8\xff") for data in (rgb, nir)
        )
        lossy_cause = ("lossy_archival_jpeg",) if lossy else ()
        # Missing RGB skips this, so the core fails it as invalid_or_missing_rgb.
        if rgb_bgr is not None and nir_img is not None and nir_img.dtype != np.uint8:
            # The core's clipping limits assume 8 bits; no approved 16-bit method yet (ai-model#3).
            causes = ("qc_not_evaluated", "unsupported_nir_bit_depth", *lossy_cause)
            return done("flagged", causes, evaluated=False)
        if nir_img is not None and nir_img.ndim == 3 and nir_img.shape[2] == 4:
            nir_img = nir_img[:, :, :3]  # drop alpha; the core converts 3-channel NIR itself

        result = evaluate_capture_qc(rgb_bgr, nir_img, require_nir=True, **THRESHOLDS)
        causes = (*("nir_missing" if f == "missing_nir" else f for f in result.flags), *lossy_cause)
        status: QcStatus = "failed" if not result.passed else "flagged" if lossy else "passed"
        return done(
            status,
            causes,
            evaluated=True,
            core_flags=list(result.flags),
            metrics={
                "laplacian_var_rgb": result.laplacian_var_rgb,
                "laplacian_var_nir": result.laplacian_var_nir,
                "clipped_high_frac_rgb": result.clipped_high_frac_rgb,
                "clipped_low_frac_rgb": result.clipped_low_frac_rgb,
                "clipped_high_frac_nir": result.clipped_high_frac_nir,
            },
        )
