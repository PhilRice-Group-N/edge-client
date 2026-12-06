"""Typed local API wire models."""

import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, SecretStr, field_validator
from pydantic.alias_generators import to_camel

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Mode = Literal["production", "training"]
CANONICAL_UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)


class WireModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class RequestModel(WireModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class Region(WireModel):
    id: Identifier
    name: str


class Device(WireModel):
    id: UUID
    name: str
    region_id: Identifier
    mode: Mode


class CapturePair(WireModel):
    id: Identifier
    index: int = Field(ge=1)
    captured_at: datetime
    rgb_url: str = Field(pattern=r"^/local/media/pairs/[A-Za-z0-9_-]+/rgb$")
    nir_url: str = Field(pattern=r"^/local/media/pairs/[A-Za-z0-9_-]+/nir$")
    source: Literal["synthetic"]


class Session(WireModel):
    id: Identifier
    operator_name: str | None
    name: str
    variety: str | None
    storage_label: str
    pairs: list[CapturePair]


class EdgeConfig(WireModel):
    device_id: UUID
    api_base_url: str
    edge_mode: Mode
    device_secret_set: bool


class Registration(WireModel):
    device: Device | None


class RegisterRequest(RequestModel):
    region_id: Identifier


class ClaimRequest(RequestModel):
    device_id: UUID

    @field_validator("device_id", mode="before")
    @classmethod
    def canonical_device_id(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("deviceId must be a hyphenated UUID")
        value = value.strip()
        if not CANONICAL_UUID_RE.fullmatch(value):
            raise ValueError("deviceId must be a hyphenated UUID")
        return value.lower()


class CaptureRequest(RequestModel):
    replace_pair_id: Identifier | None = None


class CreateSessionRequest(RequestModel):
    operator_name: str | None
    name: str
    variety: str | None

    @field_validator("operator_name", "name", "variety")
    @classmethod
    def trim(cls, value: str | None, info) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if len(value) > 120 or (info.field_name == "name" and not value):
            raise ValueError("must contain 1 to 120 characters")
        return value or None


class ButtonEvent(WireModel):
    id: int
    pressed_at: datetime


class ButtonEvents(WireModel):
    events: list[ButtonEvent]
    cursor: int = Field(ge=0)


class SubmitResult(WireModel):
    queued_pairs: int = Field(ge=0)
    step: Literal["queued"]


class TrainingStats(WireModel):
    captured: int = Field(ge=0)
    saved_for_export: int = Field(ge=0)
    last: datetime | None


class SaveConfigRequest(RequestModel):
    device_id: UUID | None = None
    api_base_url: HttpUrl | None = None
    edge_mode: Mode | None = None
    device_secret: SecretStr | None = Field(default=None, min_length=1, max_length=256)


class LocalStats(WireModel):
    pairs_on_disk: int = Field(ge=0)


class Health(WireModel):
    status: Literal["ok"]
    service: Literal["grainvision-edge"]
    version: str
    api_version: str
    contract_status: Literal["provisional"]
    data_source: Literal["fixture"]
    kiosk_ui: Literal["available", "missing"]
    lan_listener: Literal["disabled"]
