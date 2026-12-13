"""Mode B legacy Pi capture: IMX708 NoIR camera, GPIO 17 relay illumination, GPIO 27 button.

EDGE-M3-02 #15. One RGB (white light) frame then one NIR frame under the capture lock, at a
fixed manual exposure and gain per channel that is verified against the frame metadata, encoded
as lossless PNG. GPIO 17 only selects white or NIR (both levels light a lamp), so OFF is a third
state on a separate lamp power line. Nothing is driven unless the owner arms it with all three
states verified on the wiring; unarmed, a capture fails before any GPIO line is requested.
``off()`` runs in ``finally``, but nothing in Python can switch the lamp off after SIGKILL or
power loss: that needs the power line to fail safe in hardware.
"""

import json
import logging
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Protocol

from edge.hal import CaptureBackend, CaptureBundle, CaptureFailed

log = logging.getLogger(__name__)

RELAY_PIN = 17
BUTTON_PIN = 27
CHIP = "/dev/gpiochip0"
Channel = Literal["nir", "white"]


# The sensor quantizes exposure to whole lines and gain to its register steps.
TOLERANCE = 0.05


@dataclass(frozen=True)
class Exposure:
    exposure_us: int
    analogue_gain: float
    ev: float | None = None
    lens_position: float | None = None
    auto_exposure: bool = False


@dataclass(frozen=True)
class Frame:
    png: bytes
    exposure_us: int
    analogue_gain: float


def matches(wanted: Exposure, exposure_us: float | None, gain: float | None) -> bool:
    if exposure_us is None or gain is None:
        return False
    if wanted.auto_exposure:
        return abs(gain - wanted.analogue_gain) / wanted.analogue_gain <= 0.15
    return (
        abs(exposure_us - wanted.exposure_us) <= wanted.exposure_us * TOLERANCE
        and abs(gain - wanted.analogue_gain) <= wanted.analogue_gain * TOLERANCE
    )


class Camera(Protocol):
    def capture(self, exposure: Exposure) -> Frame: ...
    def close(self) -> None: ...


class Illumination(Protocol):
    def select(self, channel: Channel) -> None: ...
    def off(self) -> None: ...
    def close(self) -> None: ...


@dataclass(frozen=True)
class RelayLevels:
    """Levels the owner verified on the physical wiring. No defaults: they would be guesses.

    ``white``/``nir`` are GPIO 17 selector levels; the lamp is lit only while ``power_pin``
    is at ``power_on``. OFF is the power line at the other level, whatever the selector says.
    """

    white: int
    nir: int
    power_pin: int
    power_on: int


class DisarmedIllumination:
    """The default: refuses to light anything, so no capture can run."""

    def select(self, channel: Channel) -> None:
        raise CaptureFailed("legacy Pi illumination is not armed (relay wiring unverified)")

    def off(self) -> None:
        pass

    def close(self) -> None:
        pass


class GpioRelayIllumination:
    """GPIO 17 selector plus a lamp power line, through libgpiod 2. Only built when armed."""

    def __init__(self, levels: RelayLevels, chip: str = CHIP, pin: int = RELAY_PIN) -> None:
        import gpiod
        from gpiod.line import Direction, Value

        self._levels, self._pin = levels, pin
        self._value = {0: Value.INACTIVE, 1: Value.ACTIVE}
        self._off = 1 - levels.power_on
        self._request = gpiod.request_lines(  # power line first requested at OFF
            chip,
            consumer="grainvision-edge-relay",
            config={
                levels.power_pin: gpiod.LineSettings(
                    direction=Direction.OUTPUT, output_value=self._value[self._off]
                ),
                pin: gpiod.LineSettings(
                    direction=Direction.OUTPUT, output_value=self._value[levels.white]
                ),
            },
        )

    def _set(self, pin: int, level: int) -> None:
        self._request.set_value(pin, self._value[level])

    def select(self, channel: Channel) -> None:
        # Power off while the selector switches, so no other lamp flashes in between.
        self._set(self._levels.power_pin, self._off)
        self._set(self._pin, self._levels.nir if channel == "nir" else self._levels.white)
        self._set(self._levels.power_pin, self._levels.power_on)

    def off(self) -> None:
        self._set(self._levels.power_pin, self._off)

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

    def capture(self, exposure: Exposure, max_frames: int = 15) -> Frame:
        import cv2

        # Manual exposure and gain, no auto exposure; wait for a frame that applied them.
        self._cam.set_controls(
            {
                "AeEnable": False,
                "ExposureTime": exposure.exposure_us,
                "AnalogueGain": exposure.analogue_gain,
            }
        )
        for _ in range(max_frames):
            request = self._cam.capture_request()
            try:
                meta = request.get_metadata()
                actual = meta.get("ExposureTime"), meta.get("AnalogueGain")
                if matches(exposure, *actual):
                    array = request.make_array("main")
                    break
            finally:
                request.release()
        else:
            raise CaptureFailed(f"camera did not apply {exposure} (last {actual})")
        ok, png = cv2.imencode(".png", array)  # RGB888 is BGR in memory, as OpenCV expects
        if not ok:
            raise CaptureFailed("PNG encoding failed")
        return Frame(png.tobytes(), int(actual[0]), float(actual[1]))

    def close(self) -> None:
        self._cam.close()


class RpicamStillCamera:
    """Fallback: one ``rpicam-still`` process per frame at a fixed shutter and gain.

    The frame's own metadata (``--metadata``) supplies the recorded exposure and gain.
    """

    def __init__(self, timeout_s: float = 20.0, settle_ms: int = 2000) -> None:
        self._timeout_s = timeout_s
        self._settle_ms = settle_ms

    def capture(self, exposure: Exposure) -> Frame:
        with tempfile.TemporaryDirectory() as tmp:
            image, meta = Path(tmp, "frame.png"), Path(tmp, "meta.json")
            command = [
                "rpicam-still", "-n", "-t", str(self._settle_ms), "-e", "png", "-o", str(image),
                "--gain", str(exposure.analogue_gain),
                "--metadata", str(meta), "--metadata-format", "json",
            ]  # fmt: skip
            if not exposure.auto_exposure:
                command.extend(["--shutter", str(exposure.exposure_us)])
            if exposure.ev is not None:
                command.extend(["--ev", str(exposure.ev)])
            if exposure.lens_position is not None:
                command.extend(["--autofocus-mode", "manual", "--lens-position", str(exposure.lens_position)])
            try:
                subprocess.run(command, capture_output=True, timeout=self._timeout_s, check=True)
                data = json.loads(meta.read_text())
                png = image.read_bytes()
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                raise CaptureFailed(f"rpicam-still failed: {error}") from error
        actual = data.get("ExposureTime"), data.get("AnalogueGain")
        if not matches(exposure, *actual):
            raise CaptureFailed(f"rpicam-still did not apply {exposure} (got {actual})")
        return Frame(png, int(actual[0]), float(actual[1]))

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
    """Mode B. RGB then NIR under one lock; the lamp goes off whatever happens in between."""

    def __init__(
        self,
        camera: Camera,
        illumination: Illumination,
        exposures: dict[Channel, Exposure],
        *,
        settle_s: float = 0.5,
        provenance: dict[str, Any] | None = None,
    ) -> None:
        super().__init__()
        self._camera, self._illumination, self._settle_s = camera, illumination, settle_s
        self._exposures, self._provenance = exposures, provenance or {}
        self._button: Any = None

    def attach_button(self, button_factory=GpioButton) -> None:
        self._button = button_factory(self.press_button)

    def _frame(self, channel: Channel) -> Frame:
        self._illumination.select(channel)
        time.sleep(self._settle_s)
        frame = self._camera.capture(self._exposures[channel])
        if not frame.png:
            raise CaptureFailed(f"empty {channel} frame")
        return frame

    def _capture(self) -> CaptureBundle:
        at = datetime.now(UTC)
        try:
            rgb = self._frame("white")
            nir = self._frame("nir")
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
            illumination="relay_white_then_nir",
            provenance={
                **self._provenance,
                "format": "png",
                "exposure_mode": "manual",
                "rgb": {"exposure_us": rgb.exposure_us, "analogue_gain": rgb.analogue_gain},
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
    camera: Literal["picamera2", "rpicam-still"],
    levels: RelayLevels | None,
    exposures: dict[Channel, Exposure],
    settle_ms: int = 2000,
) -> LegacyPiBackend:
    """Real hardware. ``levels`` None keeps the relay untouched (disarmed)."""
    illumination: Illumination = (
        GpioRelayIllumination(levels) if levels is not None else DisarmedIllumination()
    )
    cam: Camera = Picamera2Camera() if camera == "picamera2" else RpicamStillCamera(settle_ms=settle_ms)
    backend = LegacyPiBackend(cam, illumination, exposures, provenance={"camera": camera})
    backend.attach_button()
    return backend
