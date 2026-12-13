"""Mode B legacy Pi backend with mocked camera, relay and button (EDGE-M3-02 #15)."""

import sys
import threading
import types

import pytest
from pydantic import ValidationError

from edge.hal import CaptureBusy, CaptureFailed
from edge.hal.legacy_pi import (
    DisarmedIllumination,
    Exposure,
    Frame,
    GpioRelayIllumination,
    LegacyPiBackend,
    RelayLevels,
    matches,
)
from edge.settings import Settings

EXPOSURES = {"white": Exposure(20_000, 2.0), "nir": Exposure(40_000, 4.0)}


class FakeIllumination:
    def __init__(self) -> None:
        self.log: list[str] = []

    def select(self, channel):
        self.log.append(channel)

    def off(self):
        self.log.append("off")

    def close(self):
        self.log.append("closed")


class FakeCamera:
    """Applies the requested exposure (quantized slightly), unless told to ignore it."""

    def __init__(self, illumination, fail_on=None, gate=None, ignore=False) -> None:
        self.illumination, self.fail_on, self.gate, self.ignore = (
            illumination,
            fail_on,
            gate,
            ignore,
        )
        self.closed = False

    def capture(self, exposure):
        lit = self.illumination.log[-1]
        if self.gate:
            self.gate.wait(2)
        if lit == self.fail_on:
            raise OSError("camera timeout")
        actual = (
            (10_000, 1.0) if self.ignore else (exposure.exposure_us - 7, exposure.analogue_gain)
        )
        if not matches(exposure, *actual):
            raise CaptureFailed("exposure not applied")
        return Frame(f"png-{lit}".encode(), *actual)

    def close(self):
        self.closed = True


def backend(**kw):
    light = FakeIllumination()
    return LegacyPiBackend(FakeCamera(light, **kw), light, EXPOSURES, settle_s=0), light


def test_capture_is_white_then_nir_then_off_with_locked_exposure():
    b, light = backend()
    with b.capture() as bundle:
        pass
    assert light.log == ["white", "nir", "off"]
    assert (bundle.rgb, bundle.nir) == (b"png-white", b"png-nir")
    assert (bundle.capture_source, bundle.is_synthetic) == ("legacy_rpi_noir", False)
    assert bundle.illumination == "relay_white_then_nir"
    assert (bundle.exposure_us, bundle.analogue_gain) == (19_993, 2.0)
    assert bundle.provenance["exposure_mode"] == "manual"
    assert bundle.provenance["rgb"] == {"exposure_us": 19_993, "analogue_gain": 2.0}
    assert bundle.provenance["nir"] == {"exposure_us": 39_993, "analogue_gain": 4.0}


def test_unapplied_exposure_fails_and_turns_light_off():
    b, light = backend(ignore=True)
    with pytest.raises(CaptureFailed, match="exposure"), b.capture():
        pass
    assert light.log == ["white", "off"]


def test_matches_tolerance():
    want = Exposure(20_000, 2.0)
    assert matches(want, 20_900, 2.05)
    assert not matches(want, 22_000, 2.0)
    assert not matches(want, None, 2.0)


@pytest.mark.parametrize("fail_on", ["white", "nir"])
def test_failure_raises_capture_failed_and_turns_light_off(fail_on):
    b, light = backend(fail_on=fail_on)
    with pytest.raises(CaptureFailed), b.capture():
        pass
    assert light.log[-1] == "off"


def test_disarmed_illumination_refuses_before_any_frame():
    cam = FakeCamera(FakeIllumination())
    b = LegacyPiBackend(cam, DisarmedIllumination(), EXPOSURES, settle_s=0)
    with pytest.raises(CaptureFailed, match="not armed"), b.capture():
        pass


def test_capture_lock_rejects_overlap():
    gate = threading.Event()
    b, _ = backend(gate=gate)
    started = threading.Thread(target=lambda: b.capture().__enter__())
    started.start()
    while not b._lock.locked():
        pass
    with pytest.raises(CaptureBusy), b.capture():
        pass
    gate.set()
    started.join()


def test_button_and_close():
    b, light = backend()
    presses = []
    b.attach_button(lambda on_press: presses.append(on_press) or FakeIllumination())
    presses[0]()
    assert b.button_events(0)[1] == 1
    b.close()
    assert light.log[-1] == "closed" and b._camera.closed


@pytest.fixture
def fake_gpiod(monkeypatch):
    """A gpiod 2 stand-in recording every line level, in order."""
    writes: list[tuple[int, int]] = []

    class Request:
        released = False

        def set_value(self, pin, value):
            writes.append((pin, value))

        def release(self):
            Request.released = True

    def request_lines(chip, consumer, config):
        for pin, settings in config.items():  # initial levels, in request order
            writes.append((pin, settings.output_value))
        return Request()

    gpiod = types.ModuleType("gpiod")
    gpiod.request_lines = request_lines
    gpiod.LineSettings = lambda **kw: types.SimpleNamespace(**kw)
    line = types.ModuleType("gpiod.line")
    line.Direction = types.SimpleNamespace(OUTPUT="out")
    line.Value = types.SimpleNamespace(INACTIVE=0, ACTIVE=1)
    monkeypatch.setitem(sys.modules, "gpiod", gpiod)
    monkeypatch.setitem(sys.modules, "gpiod.line", line)
    return writes, Request


def test_relay_has_a_real_off_state_on_the_power_line(fake_gpiod):
    writes, request = fake_gpiod
    relay = GpioRelayIllumination(RelayLevels(white=1, nir=0, power_pin=22, power_on=1))
    assert writes == [(22, 0), (17, 1)]  # requested with the lamp powered off
    writes.clear()
    relay.select("white")
    assert writes == [(22, 0), (17, 1), (22, 1)]
    writes.clear()
    relay.select("nir")
    assert writes == [(22, 0), (17, 0), (22, 1)]  # off while the selector switches
    writes.clear()
    relay.off()
    assert writes == [(22, 0)]
    writes.clear()
    relay.close()
    assert writes == [(22, 0)] and request.released


def test_default_is_disarmed():
    s = Settings()
    assert not s.legacy_pi_illumination_armed and s.legacy_pi_power_pin is None


def test_arming_needs_verified_three_states(monkeypatch):
    monkeypatch.setenv("GV_EDGE_LEGACY_PI_ILLUMINATION_ARMED", "true")
    with pytest.raises(ValidationError, match="power line"):
        Settings()
    monkeypatch.setenv("GV_EDGE_LEGACY_PI_RELAY_WHITE_LEVEL", "1")
    monkeypatch.setenv("GV_EDGE_LEGACY_PI_RELAY_NIR_LEVEL", "0")
    with pytest.raises(ValidationError, match="power line"):  # selector alone has no OFF
        Settings()
    monkeypatch.setenv("GV_EDGE_LEGACY_PI_POWER_PIN", "17")
    monkeypatch.setenv("GV_EDGE_LEGACY_PI_POWER_ON_LEVEL", "1")
    with pytest.raises(ValidationError, match="selector"):
        Settings()
    monkeypatch.setenv("GV_EDGE_LEGACY_PI_POWER_PIN", "22")
    monkeypatch.setenv("GV_EDGE_LEGACY_PI_RELAY_NIR_LEVEL", "1")
    with pytest.raises(ValidationError, match="distinct"):
        Settings()
    monkeypatch.setenv("GV_EDGE_LEGACY_PI_RELAY_NIR_LEVEL", "0")
    assert Settings().legacy_pi_power_pin == 22


def test_rpicam_still_optional_ev_and_lens_position(monkeypatch, tmp_path):
    import json
    from pathlib import Path
    from unittest.mock import MagicMock
    from edge.hal.legacy_pi import Exposure, RpicamStillCamera

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        out_idx = cmd.index("-o") + 1
        meta_idx = cmd.index("--metadata") + 1
        Path(cmd[out_idx]).write_bytes(b"png")
        Path(cmd[meta_idx]).write_text(json.dumps({"ExposureTime": 40000, "AnalogueGain": 2.0}))
        return MagicMock(returncode=0)

    monkeypatch.setattr("edge.hal.legacy_pi.subprocess.run", fake_run)
    cam = RpicamStillCamera()
    cam.capture(Exposure(40000, 2.0))
    assert "--ev" not in calls[0]
    assert "--lens-position" not in calls[0]

    cam.capture(Exposure(40000, 2.0, ev=0.0, lens_position=9.5))
    assert "--ev" in calls[1] and "0.0" in calls[1]
    assert "--autofocus-mode" in calls[1] and "manual" in calls[1]
    assert "--lens-position" in calls[1] and "9.5" in calls[1]
