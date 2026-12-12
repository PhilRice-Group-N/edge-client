"""Synthetic capture backend for development and tests. Every pair it makes is synthetic."""

import itertools
from datetime import UTC, datetime

from edge.hal import CaptureBackend, CaptureBundle


def synthetic_svg(channel: str, number: int, at: datetime) -> bytes:
    """A visibly SYNTHETIC placeholder image; ``number`` and ``at`` make each one unique."""
    fill, ink = ("#c8b98a", "#1a1a1a") if channel == "rgb" else ("#3a3a3a", "#f5f5f5")
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="160">'
        f'<rect width="320" height="160" fill="{fill}"/>'
        f'<text x="20" y="70" fill="{ink}">SYNTHETIC {channel.upper()}</text>'
        f'<text x="20" y="100" fill="{ink}">#{number} {at.isoformat()}</text></svg>'
    ).encode()


class SimulatedBackend(CaptureBackend):
    """No hardware. ``press_button()`` stands in for the physical capture button."""

    def __init__(self) -> None:
        super().__init__()
        self._count = itertools.count(1)

    def _capture(self) -> CaptureBundle:
        number = next(self._count)
        at = datetime.now(UTC)
        return CaptureBundle(
            rgb=synthetic_svg("rgb", number, at),
            nir=synthetic_svg("nir", number, at),
            # The contract has no synthetic capture_source; is_synthetic carries the label.
            capture_source="dataset_replay",
            is_synthetic=True,
            captured_at=at,
            exposure_us=10_000,
            analogue_gain=1.0,
            illumination="simulated",
            provenance={"generator": "simulated_backend"},
        )
