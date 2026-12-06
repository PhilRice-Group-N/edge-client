"""Load and validate immutable, synthetic success fixtures."""

import json
from functools import lru_cache
from importlib.resources import files

from pydantic import TypeAdapter

from edge.api.local import schemas as s

FIXTURE_MODELS = {
    "device_getRegistration": s.Registration,
    "device_listRegions": list[s.Region],
    "device_register": s.Device,
    "device_claim": s.Device,
    "capture_capturePair": s.CapturePair,
    "capture_onButtonPress": s.ButtonEvents,
    "sessions_create": s.Session,
    "sessions_deletePair": s.Session,
    "submission_submit": s.SubmitResult,
    "training_capturePair": s.CapturePair,
    "training_stats": s.TrainingStats,
    "settings_getConfig": s.EdgeConfig,
    "settings_localStats": s.LocalStats,
}


@lru_cache
def fixture(operation_id: str):
    model = FIXTURE_MODELS[operation_id]
    path = files("edge.api.local").joinpath("fixtures", f"{operation_id}.json")
    return TypeAdapter(model).validate_python(json.loads(path.read_text(encoding="utf-8")))


def payload(operation_id: str) -> dict | list:
    return TypeAdapter(FIXTURE_MODELS[operation_id]).dump_python(
        fixture(operation_id), mode="json", by_alias=True
    )
