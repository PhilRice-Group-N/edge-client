"""Environment settings and binding safety checks."""

from ipaddress import ip_address
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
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
    capture_backend: Literal["simulated", "replay"] = "simulated"
    replay_manifest: Path | None = None

    # Outbox sync (EDGE-M1-05 #8). Unset: captures stay queued locally and no worker runs.
    sync_url: str | None = None
    sync_device_id: str | None = None
    # Placeholder credential for the fake server; real device credentials are EDGE-M2-01 #12.
    sync_device_token: SecretStr | None = None
    sync_timeout_seconds: float = Field(default=30.0, gt=0)
    sync_backoff_base_seconds: float = Field(default=2.0, gt=0)
    sync_backoff_cap_seconds: float = Field(default=300.0, gt=0)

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
    def sync_needs_identity(self) -> "Settings":
        if self.sync_url is None:
            return self
        if not self.sync_device_id or self.sync_device_token is None:
            raise ValueError(
                "GV_EDGE_SYNC_URL requires GV_EDGE_SYNC_DEVICE_ID and GV_EDGE_SYNC_DEVICE_TOKEN"
            )
        if self.sync_backoff_cap_seconds < self.sync_backoff_base_seconds:
            raise ValueError("the sync backoff cap must not be below its base")
        return self

    @model_validator(mode="after")
    def replay_needs_manifest(self) -> "Settings":
        if self.capture_backend == "replay" and self.replay_manifest is None:
            raise ValueError("GV_EDGE_CAPTURE_BACKEND=replay needs GV_EDGE_REPLAY_MANIFEST")
        return self

    @model_validator(mode="after")
    def lan_is_not_available(self) -> "Settings":
        if self.lan_enabled:
            raise ValueError(
                "GV_EDGE_LAN_ENABLED is not authorized or implemented (EDGE-M1-07 #10)"
            )
        return self
