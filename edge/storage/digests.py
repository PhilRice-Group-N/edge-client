"""Canonical sync-envelope serialization shared with the WG3 digest vectors."""

from __future__ import annotations

import hashlib
import json
from typing import Any

SYNC_ENVELOPE_FIELDS = frozenset({"event_type", "payload", "assets", "image_pair_id", "run_id"})


def _require_integer_numbers(value: Any, path: str = "payload") -> None:
    if isinstance(value, bool) or value is None or isinstance(value, (str, int)):
        return
    if isinstance(value, float):
        raise ValueError(f"{path} contains a non-integer numeric value")
    if isinstance(value, list):
        for index, item in enumerate(value):
            _require_integer_numbers(item, f"{path}[{index}]")
    elif isinstance(value, dict):
        for key, item in value.items():
            _require_integer_numbers(item, f"{path}.{key}")
    else:
        raise TypeError(f"{path} contains unsupported value {type(value).__name__}")


def canonical_sync_envelope(envelope: dict[str, Any]) -> str:
    """Return the WG3 v1 UTF-8 JSON canonical form for a sync envelope."""
    if set(envelope) != SYNC_ENVELOPE_FIELDS:
        missing = sorted(SYNC_ENVELOPE_FIELDS - set(envelope))
        extra = sorted(set(envelope) - SYNC_ENVELOPE_FIELDS)
        raise ValueError(f"invalid sync envelope fields; missing={missing}, extra={extra}")
    if not isinstance(envelope["assets"], list):
        raise TypeError("assets must be a list")
    _require_integer_numbers(envelope["payload"])
    assets = sorted(envelope["assets"], key=lambda asset: (asset["role"], asset["sha256"]))
    normalized = {**envelope, "assets": assets}
    return json.dumps(
        normalized,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
        allow_nan=False,
    )


def sync_payload_sha256(envelope: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_sync_envelope(envelope).encode("utf-8")).hexdigest()
