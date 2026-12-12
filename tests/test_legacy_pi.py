"""Mode B legacy Pi backend with mocked camera, relay and button (EDGE-M3-02 #15)."""

import threading

import pytest
from pydantic import ValidationError

from edge.hal import CaptureBusy, CaptureFailed
from edge.hal.legacy_pi import DisarmedIllumination, Frame, LegacyPiBackend
from edge.settings import Settings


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
    def __init__(self, illumination, fail_on=None, gate=None) -> None:
        self.illumination, self.fail_on, self.gate = illumination, fail_on, gate
        self.closed = False

    def capture(self):
        lit = self.illumination.log[-1]
        if self.gate:
            self.gate.wait(2)
        if lit == self.fail_on:
            raise OSError("camera timeout")
        return Frame(f"png-{lit}".encode(), 1000 if lit == "white" else 2000, 2.0)

    def close(self):
        self.closed = True


def backend(fail_on=None, gate=None):
    light = FakeIllumination()
    return LegacyPiBackend(FakeCamera(light, fail_on, gate), light, settle_s=0), light


def test_capture_is_nir_then_white_then_off_and_genuine():
    b, light = backend()
    with b.capture() as bundle:
        pass
    assert light.log == ["nir", "white", "off"]
    assert (bundle.nir, bundle.rgb) == (b"png-nir", b"png-white")
    assert (bundle.capture_source, bundle.is_synthetic) == ("legacy_rpi_noir", False)
    assert (bundle.exposure_us, bundle.analogue_gain) == (1000, 2.0)
    assert bundle.provenance["nir"] == {"exposure_us": 2000, "analogue_gain": 2.0}


@pytest.mark.parametrize("fail_on", ["nir", "white"])
def test_failure_raises_capture_failed_and_turns_light_off(fail_on):
    b, light = backend(fail_on)
    with pytest.raises(CaptureFailed), b.capture():
        pass
    assert light.log[-1] == "off"


def test_disarmed_illumination_refuses_before_any_frame():
    cam = FakeCamera(FakeIllumination())
    b = LegacyPiBackend(cam, DisarmedIllumination(), settle_s=0)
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


def test_arming_needs_verified_distinct_levels(monkeypatch):
    monkeypatch.setenv("GV_EDGE_LEGACY_PI_ILLUMINATION_ARMED", "true")
    with pytest.raises(ValidationError, match="verified"):
        Settings()
    monkeypatch.setenv("GV_EDGE_LEGACY_PI_RELAY_NIR_LEVEL", "0")
    monkeypatch.setenv("GV_EDGE_LEGACY_PI_RELAY_WHITE_LEVEL", "0")
    monkeypatch.setenv("GV_EDGE_LEGACY_PI_RELAY_OFF_LEVEL", "0")
    with pytest.raises(ValidationError, match="distinct"):
        Settings()
    monkeypatch.setenv("GV_EDGE_LEGACY_PI_RELAY_WHITE_LEVEL", "1")
    assert Settings().legacy_pi_illumination_armed


def test_default_is_disarmed():
    s = Settings()
    assert not s.legacy_pi_illumination_armed and s.legacy_pi_relay_off_level is None
