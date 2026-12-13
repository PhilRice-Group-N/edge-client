"""Environment settings and binding safety checks."""

from ipaddress import ip_address
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="GV_EDGE_", env_file=".env", extra="ignore", hide_input_in_errors=True
    )

    env: Literal["dev", "test", "prod"] = "dev"
    log_level: Literal["CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"] = "INFO"
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    lan_enabled: bool = False
    kiosk_dist_dir: Path = Path(__file__).resolve().parents[2] / "kiosk-ui" / "dist"
    allowed_hosts: list[str] = ["127.0.0.1", "localhost", "[::1]"]
    data_dir: Path = Path(__file__).resolve().parents[2] / "data"
    capture_backend: Literal["simulated", "replay", "legacy_pi"] = "simulated"
    replay_manifest: Path | None = None
    # Mode B legacy Pi (EDGE-M3-02 #15). GPIO 17 only selects white or NIR: both of its levels
    # light a lamp, so OFF is a third state that needs a separate, physically verified lamp
    # power line. Nothing is driven until the owner has verified all three states and arms it.
    legacy_pi_camera: Literal["picamera2", "rpicam-still"] = "picamera2"
    legacy_pi_illumination_armed: bool = False
    legacy_pi_relay_white_level: int | None = Field(default=None, ge=0, le=1)
    legacy_pi_relay_nir_level: int | None = Field(default=None, ge=0, le=1)
    legacy_pi_power_pin: int | None = Field(default=None, ge=0, le=27)
    legacy_pi_power_on_level: int | None = Field(default=None, ge=0, le=1)
    # Fixed manual exposure per channel: auto exposure and auto gain stay off.
    legacy_pi_settle_ms: int = Field(default=2000, gt=0)
    legacy_pi_white_exposure_us: int = Field(default=20_000, gt=0)
    legacy_pi_white_gain: float = Field(default=2.0, ge=1.0)
    legacy_pi_white_auto_exposure: bool = False
    legacy_pi_white_ev: float | None = None
    legacy_pi_white_lens_position: float | None = None
    legacy_pi_nir_exposure_us: int = Field(default=40_000, gt=0)
    legacy_pi_nir_gain: float = Field(default=2.0, ge=1.0)
    legacy_pi_nir_auto_exposure: bool = False
    legacy_pi_nir_ev: float | None = None
    legacy_pi_nir_lens_position: float | None = None

    # Outbox sync (EDGE-M1-05 #8). Unset: captures stay queued locally and no worker runs.
    # The device credential is not a setting: it lives in the data dir (edge/identity, #12).
    sync_url: str | None = None
    sync_timeout_seconds: float = Field(default=30.0, gt=0)
    sync_backoff_base_seconds: float = Field(default=2.0, gt=0)
    sync_backoff_cap_seconds: float = Field(default=300.0, gt=0)
    # The api-server sample training pairs are filed under (EDGE-M2-02 #13); unset, training
    # pairs are stored but fail to sync.
    # shortcut: one setting until OD-16 decides how lots are registered.
    training_sample_id: UUID | None = None
    # Hybrid host inference model artifact ID (DEMO-E2E / #16 presentation authorization).
    hybrid_model_artifact_id: UUID | None = None

    @field_validator("host")
    @classmethod
    def loopback_host(cls, value: str) -> str:
        if _is_loopback(value):
            return value
        raise ValueError("GV_EDGE_HOST must be a loopback address while LAN is disabled")

    @field_validator("sync_url")
    @classmethod
    def sync_url_is_safe(cls, value: str | None) -> str | None:
        if value is None:
            return None
        url = urlsplit(value)
        if url.scheme not in ("http", "https") or not url.hostname:
            raise ValueError("GV_EDGE_SYNC_URL must be an http(s) URL")
        if url.username or url.password or url.query or url.fragment:
            raise ValueError("GV_EDGE_SYNC_URL must not carry credentials, a query or a fragment")
        if url.scheme == "http" and not _is_loopback(url.hostname):
            raise ValueError("GV_EDGE_SYNC_URL needs https unless it is a loopback address")
        return value.rstrip("/")

    @model_validator(mode="after")
    def sync_backoff_is_ordered(self) -> "Settings":
        if self.sync_backoff_cap_seconds < self.sync_backoff_base_seconds:
            raise ValueError("the sync backoff cap must not be below its base")
        return self

    @model_validator(mode="after")
    def replay_needs_manifest(self) -> "Settings":
        if self.capture_backend == "replay" and self.replay_manifest is None:
            raise ValueError("GV_EDGE_CAPTURE_BACKEND=replay needs GV_EDGE_REPLAY_MANIFEST")
        return self

    @model_validator(mode="after")
    def armed_relay_needs_verified_off_state(self) -> "Settings":
        if not self.legacy_pi_illumination_armed:
            return self
        white, nir = self.legacy_pi_relay_white_level, self.legacy_pi_relay_nir_level
        pin, on = self.legacy_pi_power_pin, self.legacy_pi_power_on_level
        if None in (white, nir, pin, on) or white == nir:
            raise ValueError(
                "GV_EDGE_LEGACY_PI_ILLUMINATION_ARMED needs distinct verified white and NIR "
                "selector levels and a verified lamp power line (pin and on level) for OFF"
            )
        if pin in (17, 27):
            raise ValueError("the lamp power line must not be the selector (17) or button (27)")
        return self

    @model_validator(mode="after")
    def lan_is_not_available(self) -> "Settings":
        if self.lan_enabled:
            raise ValueError(
                "GV_EDGE_LAN_ENABLED is not authorized or implemented (EDGE-M1-07 #10)"
            )
        return self
