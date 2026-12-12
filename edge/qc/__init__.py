"""Capture QC port and the adapter for the pinned grainvision_core gate (EDGE-M1-04 #7).

The edge owns no QC math or thresholds (ADR-3): ``CoreCaptureQc`` decodes a pair and calls
``grainvision_core.qc.evaluate_capture_qc``, then maps the result the way api-server's
``app/core_adapter/grainvision_qc.py`` does, so device and server QC agree.
"""

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import cv2
import grainvision_core
import numpy as np
from grainvision_core.qc import evaluate_capture_qc

QcStatus = Literal["passed", "failed", "flagged"]

# The core's defaults, passed explicitly so a core upgrade cannot change them silently.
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
    report: dict[str, Any] = field(default_factory=dict)  # stored as ImagePair.qc_flags


class CaptureQcFailed(Exception):
    """The pair failed Capture QC. Nothing was stored."""

    def __init__(self, result: QcResult) -> None:
        super().__init__(", ".join(result.causes))
        self.result = result


class CaptureQc(Protocol):
    def evaluate(self, rgb: bytes, nir: bytes) -> QcResult: ...


def _decode(data: bytes, flags: int) -> np.ndarray | None:
    try:
        return cv2.imdecode(np.frombuffer(data, np.uint8), flags) if data else None
    except cv2.error:
        return None


class CoreCaptureQc:
    """The genuine adapter: every pair the edge stores goes through this."""

    def evaluate(self, rgb: bytes, nir: bytes) -> QcResult:
        report: dict[str, Any] = {
            "qc_engine": "grainvision_core",
            "core_version": grainvision_core.__version__,
            "core_function": "grainvision_core.qc.evaluate_capture_qc",
            "require_nir": True,
            "thresholds": {**THRESHOLDS, "status": "provisional"},
        }

        def unevaluated(status: QcStatus, *causes: str) -> QcResult:
            return QcResult(status, causes, {**report, "evaluated": False, "causes": list(causes)})

        if any(data.lstrip().startswith((b"<svg", b"<?xml")) for data in (rgb, nir)):
            # Synthetic SVG placeholders have no pixels to check: never a pass.
            return unevaluated("flagged", "qc_not_evaluated", "synthetic_placeholder")
        # shortcut: IMREAD_COLOR reduces a 16-bit RGB file to 8 bits; revisit if a capture
        # source ever writes 16-bit RGB.
        rgb_bgr = _decode(rgb, cv2.IMREAD_COLOR)
        nir_img = _decode(nir, cv2.IMREAD_UNCHANGED)
        bad = [name for name, img in (("rgb", rgb_bgr), ("nir", nir_img)) if img is None]
        if bad:
            return unevaluated("failed", *(f"{name}_undecodable" for name in bad))
        if nir_img.dtype != np.uint8:
            # The core's clipping limits assume 8 bits; no approved 16-bit method yet (ai-model#3).
            return unevaluated("flagged", "qc_not_evaluated", "unsupported_nir_bit_depth")
        if nir_img.ndim == 3 and nir_img.shape[2] == 4:
            nir_img = nir_img[:, :, :3]  # drop alpha; the core converts 3-channel NIR itself

        result = evaluate_capture_qc(rgb_bgr, nir_img, require_nir=True, **THRESHOLDS)
        causes = tuple("nir_missing" if f == "missing_nir" else f for f in result.flags)
        report.update(
            evaluated=True,
            core_flags=list(result.flags),
            causes=list(causes),
            metrics={
                "laplacian_var_rgb": result.laplacian_var_rgb,
                "laplacian_var_nir": result.laplacian_var_nir,
                "clipped_high_frac_rgb": result.clipped_high_frac_rgb,
                "clipped_low_frac_rgb": result.clipped_low_frac_rgb,
                "clipped_high_frac_nir": result.clipped_high_frac_nir,
            },
        )
        return QcResult("passed" if result.passed else "failed", causes, report)
