"""Environment settings and binding safety checks."""

from ipaddress import ip_address
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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

    @field_validator("host")
    @classmethod
    def loopback_host(cls, value: str) -> str:
        if value == "localhost":
            return value
        try:
            if ip_address(value).is_loopback:
                return value
        except ValueError:
            pass
        raise ValueError("GV_EDGE_HOST must be a loopback address while LAN is disabled")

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
