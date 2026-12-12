"""Mode B legacy Pi capture: IMX708 NoIR camera, GPIO 17 relay illumination, GPIO 27 button.

EDGE-M3-02 #15. One NIR frame then one RGB (white light) frame under the capture lock, encoded
as lossless PNG. The relay is never driven unless the owner arms it in the settings with the
relay levels they verified on the wiring (``LegacyPiSettings``); unarmed, a capture fails
before any GPIO line is requested. ``off()`` runs in ``finally``, but nothing in Python can
switch the lamp off after SIGKILL or power loss: that needs a hardware safe-off arrangement.
"""

import logging
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol

from edge.hal import CaptureBackend, CaptureBundle, CaptureFailed

log = logging.getLogger(__name__)

RELAY_PIN = 17
BUTTON_PIN = 27
CHIP = "/dev/gpiochip0"
Channel = Literal["nir", "white"]


@dataclass(frozen=True)
class Frame:
    png: bytes
    exposure_us: int | None
    analogue_gain: float | None


class Camera(Protocol):
    def capture(self) -> Frame: ...
    def close(self) -> None: ...


class Illumination(Protocol):
    def select(self, channel: Channel) -> None: ...
    def off(self) -> None: ...
    def close(self) -> None: ...


@dataclass(frozen=True)
class RelayLevels:
    """Relay output levels the owner verified on the physical wiring. No defaults: guessed."""

    nir: int
    white: int
    off: int


class DisarmedIllumination:
    """The default: refuses to light anything, so no capture can run."""

    def select(self, channel: Channel) -> None:
        raise CaptureFailed("legacy Pi illumination is not armed (relay wiring unverified)")

    def off(self) -> None:
        pass

    def close(self) -> None:
        pass


class GpioRelayIllumination:
    """GPIO 17 relay through libgpiod 2. Only built when the owner has armed it."""

    def __init__(self, levels: RelayLevels, chip: str = CHIP, pin: int = RELAY_PIN) -> None:
        import gpiod
        from gpiod.line import Direction, Value

        self._levels, self._pin = levels, pin
        self._value = {0: Value.INACTIVE, 1: Value.ACTIVE}
        self._request = gpiod.request_lines(
            chip,
            consumer="grainvision-edge-relay",
            config={
                pin: gpiod.LineSettings(
                    direction=Direction.OUTPUT, output_value=self._value[levels.off]
                )
            },
        )

    def _set(self, level: int) -> None:
        self._request.set_value(self._pin, self._value[level])

    def select(self, channel: Channel) -> None:
        self._set(self._levels.nir if channel == "nir" else self._levels.white)

    def off(self) -> None:
        self._set(self._levels.off)

    def close(self) -> None:
        try:
            self.off()
        finally:
            self._request.release()


class Picamera2Camera:
    """A persistent Picamera2 still pipeline; frames are PNG-encoded (lossless) with OpenCV."""

    def __init__(self) -> None:
        from picamera2 import Picamera2

        self._cam = Picamera2()
        self._cam.configure(self._cam.create_still_configuration(main={"format": "RGB888"}))
        self._cam.start()

    def capture(self) -> Frame:
        import cv2

        request = self._cam.capture_request()
        try:
            array, meta = request.make_array("main"), request.get_metadata()
        finally:
            request.release()
        ok, png = cv2.imencode(".png", array)  # RGB888 is BGR in memory, as OpenCV expects
        if not ok:
            raise CaptureFailed("PNG encoding failed")
        return Frame(png.tobytes(), meta.get("ExposureTime"), meta.get("AnalogueGain"))

    def close(self) -> None:
        self._cam.close()


class RpicamStillCamera:
    """Fallback: one ``rpicam-still`` process per frame, PNG to stdout. No telemetry."""

    def __init__(self, timeout_s: float = 20.0) -> None:
        self._timeout_s = timeout_s

    def capture(self) -> Frame:
        try:
            done = subprocess.run(
                ["rpicam-still", "-n", "-t", "2000", "-e", "png", "-o", "-"],
                capture_output=True,
                timeout=self._timeout_s,
                check=True,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise CaptureFailed(f"rpicam-still failed: {error}") from error
        return Frame(done.stdout, None, None)

    def close(self) -> None:
        pass


class GpioButton:
    """GPIO 27, pulled up, active low: each debounced falling edge is one press."""

    def __init__(self, on_press, chip: str = CHIP, pin: int = BUTTON_PIN) -> None:
        import gpiod
        from gpiod.line import Bias, Direction, Edge

        self._request = gpiod.request_lines(
            chip,
            consumer="grainvision-edge-button",
            config={
                pin: gpiod.LineSettings(
                    direction=Direction.INPUT,
                    bias=Bias.PULL_UP,
                    edge_detection=Edge.FALLING,
                    debounce_period=timedelta(milliseconds=50),
                )
            },
        )
        self._on_press, self._stop = on_press, threading.Event()
        self._thread = threading.Thread(target=self._run, name="gpio-button", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            if self._request.wait_edge_events(timedelta(milliseconds=500)):
                for _ in self._request.read_edge_events():
                    self._on_press()

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)
        self._request.release()


class LegacyPiBackend(CaptureBackend):
    """Mode B. NIR then RGB under one lock; the lamp goes off whatever happens in between."""

    def __init__(
        self,
        camera: Camera,
        illumination: Illumination,
        *,
        settle_s: float = 0.5,
        provenance: dict[str, Any] | None = None,
    ) -> None:
        super().__init__()
        self._camera, self._illumination, self._settle_s = camera, illumination, settle_s
        self._provenance = provenance or {}
        self._button: Any = None

    def attach_button(self, button_factory=GpioButton) -> None:
        self._button = button_factory(self.press_button)

    def _frame(self, channel: Channel) -> Frame:
        self._illumination.select(channel)
        time.sleep(self._settle_s)
        frame = self._camera.capture()
        if not frame.png:
            raise CaptureFailed(f"empty {channel} frame")
        return frame

    def _capture(self) -> CaptureBundle:
        at = datetime.now(UTC)
        try:
            nir = self._frame("nir")
            rgb = self._frame("white")
        except CaptureFailed:
            raise
        except Exception as error:  # camera/GPIO errors: nothing is stored
            log.exception("legacy Pi capture failed")
            raise CaptureFailed(str(error)) from error
        finally:
            self._illumination.off()
        return CaptureBundle(
            rgb=rgb.png,
            nir=nir.png,
            capture_source="legacy_rpi_noir",
            is_synthetic=False,
            captured_at=at,
            exposure_us=rgb.exposure_us,
            analogue_gain=rgb.analogue_gain,
            illumination="relay_nir_then_white",
            provenance={
                **self._provenance,
                "format": "png",
                "nir": {"exposure_us": nir.exposure_us, "analogue_gain": nir.analogue_gain},
            },
        )

    def close(self) -> None:
        for part in (self._button, self._illumination, self._camera):
            if part is not None:
                try:
                    part.close()
                except Exception:
                    log.exception("closing %s failed", type(part).__name__)


def open_legacy_pi(
    camera: Literal["picamera2", "rpicam-still"], levels: RelayLevels | None
) -> LegacyPiBackend:
    """Real hardware. ``levels`` None keeps the relay untouched (disarmed)."""
    illumination: Illumination = (
        GpioRelayIllumination(levels) if levels is not None else DisarmedIllumination()
    )
    cam: Camera = Picamera2Camera() if camera == "picamera2" else RpicamStillCamera()
    backend = LegacyPiBackend(cam, illumination, provenance={"camera": camera})
    backend.attach_button()
    return backend
