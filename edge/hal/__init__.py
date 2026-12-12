"""Hardware abstraction layer: capture backends behind one atomic capture lock (EDGE-M1-03 #6).

picamera2/GPIO backends arrive with EDGE-M3-02 #15; this package has the interface, Mode A
dataset replay and the synthetic simulator.
"""

import threading
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class CaptureBundle:
    """One paired RGB + NIR capture and its telemetry."""

    rgb: bytes
    nir: bytes
    capture_source: str
    is_synthetic: bool
    captured_at: datetime
    exposure_us: int | None = None
    analogue_gain: float | None = None
    illumination: str | None = None
    provenance: dict[str, Any] | None = None


class CaptureBusy(Exception):
    """Another capture or session change holds the capture lock."""


class CaptureFailed(Exception):
    """The backend produced no valid pair. Nothing was stored."""


# The kiosk polls every 300 ms (#9) and only needs presses since its cursor.
PRESS_HISTORY = 100


class CaptureBackend(ABC):
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._owner: int | None = None  # thread id holding the lock, for grab()
        self._presses: deque[tuple[int, datetime]] = deque(maxlen=PRESS_HISTORY)
        self._press_count = 0  # ids keep counting after old presses drop off
        self._presses_lock = threading.Lock()

    @contextmanager
    def locked(self, *, wait: bool = False) -> Iterator[None]:
        """Hold the capture lock. Without ``wait`` a held lock raises ``CaptureBusy`` at once."""
        if not self._lock.acquire(blocking=wait):
            raise CaptureBusy
        self._owner = threading.get_ident()
        try:
            yield
        finally:
            self._owner = None
            self._lock.release()

    @contextmanager
    def capture(self) -> Iterator[CaptureBundle]:
        """Grab a pair and keep the lock while the caller stores it, so captures never overlap."""
        with self.locked():
            yield self._capture()

    def grab(self) -> CaptureBundle:
        """Capture now. The caller must already hold ``locked()``."""
        if self._owner != threading.get_ident():
            raise RuntimeError("grab() needs the capture lock")
        return self._capture()

    @abstractmethod
    def _capture(self) -> CaptureBundle: ...

    def press_button(self) -> None:
        """Record a physical button press (the GPIO callback, or a simulated press)."""
        with self._presses_lock:
            self._press_count += 1
            self._presses.append((self._press_count, datetime.now(UTC)))

    def button_events(self, after: int) -> tuple[list[tuple[int, datetime]], int]:
        """Kept presses with id > ``after`` (ids start at 1) and the new cursor."""
        with self._presses_lock:
            presses, count = list(self._presses), self._press_count
        if after > count:  # the cursor predates a restart: replay from the start
            after = 0
        return [(i, at) for i, at in presses if i > after], count
