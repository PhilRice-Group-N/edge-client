"""Mode A: replay stored RGB + NIR pairs from a manifest, checking every SHA-256 (EDGE-M1-03 #6).

Manifest (JSON, paths relative to the manifest file)::

    {
      "format": "grainvision-replay-manifest/1",
      "pairs": [
        {
          "rgb": "pairs/0001_rgb.png",
          "nir": "pairs/0001_nir.png",
          "rgb_sha256": "<64 lowercase hex>",
          "nir_sha256": "<64 lowercase hex>",
          "synthetic": true,
          "provenance": {"capture_source": "legacy_rpi_noir", "captured_at": "..."}
        }
      ]
    }

``provenance`` is the original capture record and is stored unchanged; replay metadata is kept
beside it, never merged into it. Write a synthetic dataset with
``python -m edge.hal.replay <directory>``.
"""

import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from edge.hal import CaptureBackend, CaptureBundle, CaptureFailed
from edge.hal.simulated import synthetic_svg

MANIFEST_FORMAT = "grainvision-replay-manifest/1"
Hex64 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class ReplayPair(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rgb: str
    nir: str
    rgb_sha256: Hex64
    nir_sha256: Hex64
    synthetic: bool  # required: a pair is never assumed genuine or synthetic
    provenance: dict[str, Any]


class ReplayManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["grainvision-replay-manifest/1"]
    pairs: list[ReplayPair] = Field(min_length=1)


class DatasetReplayBackend(CaptureBackend):
    """Replays the manifest's pairs in order, wrapping at the end. The position is not persisted."""

    def __init__(self, manifest_path: Path) -> None:
        super().__init__()
        raw = manifest_path.read_bytes()
        self.manifest = ReplayManifest.model_validate_json(raw)
        if not all(pair.synthetic for pair in self.manifest.pairs):
            # Genuine pairs need the owner's usage rights, and /local v0.1.0 can only say
            # source "synthetic": replaying them needs contract v0.2.0.
            raise ValueError("replay of genuine pairs is not authorized yet")
        self.root = manifest_path.parent.resolve()
        self.manifest_name = manifest_path.name
        self.manifest_sha256 = hashlib.sha256(raw).hexdigest()
        for pair in self.manifest.pairs:
            self._resolve(pair.rgb)
            self._resolve(pair.nir)
        self._next = 0

    def _resolve(self, relative: str) -> Path:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError(f"manifest path leaves the manifest directory: {relative}")
        return path

    def _read(self, relative: str, digest: str) -> bytes:
        try:
            data = self._resolve(relative).read_bytes()
        except OSError as exc:
            raise CaptureFailed(f"replay file unreadable: {relative}") from exc
        if hashlib.sha256(data).hexdigest() != digest:
            raise CaptureFailed(f"replay digest mismatch: {relative}")
        return data

    def _capture(self) -> CaptureBundle:
        index = self._next
        # Advance even on failure, so one damaged pair does not block every later capture.
        self._next = (index + 1) % len(self.manifest.pairs)
        entry = self.manifest.pairs[index]
        rgb = self._read(entry.rgb, entry.rgb_sha256)
        nir = self._read(entry.nir, entry.nir_sha256)
        now = datetime.now(UTC)
        return CaptureBundle(
            rgb=rgb,
            nir=nir,
            capture_source="dataset_replay",
            is_synthetic=entry.synthetic,
            captured_at=now,
            provenance={
                "original": entry.provenance,
                "replay": {
                    "manifest": self.manifest_name,
                    "manifest_sha256": self.manifest_sha256,
                    "pair_index": index,
                    "rgb_sha256": entry.rgb_sha256,
                    "nir_sha256": entry.nir_sha256,
                    "replayed_at": now.isoformat(),
                },
            },
        )


def write_synthetic_manifest(directory: Path, count: int = 3) -> Path:
    """Write ``count`` synthetic pairs and their manifest into ``directory``."""
    (directory / "pairs").mkdir(parents=True, exist_ok=True)
    at = datetime.now(UTC)
    pairs = []
    for number in range(1, count + 1):
        entry: dict[str, Any] = {}
        for channel in ("rgb", "nir"):
            name = f"pairs/{number:04d}_{channel}.svg"
            data = synthetic_svg(channel, number, at)
            (directory / name).write_bytes(data)
            entry[channel] = name
            entry[f"{channel}_sha256"] = hashlib.sha256(data).hexdigest()
        entry["synthetic"] = True
        entry["provenance"] = {
            "generator": "write_synthetic_manifest",
            "created_at": at.isoformat(),
        }
        pairs.append(entry)
    path = directory / "manifest.json"
    path.write_text(json.dumps({"format": MANIFEST_FORMAT, "pairs": pairs}, indent=2) + "\n")
    return path


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m edge.hal.replay <directory>")
    print(write_synthetic_manifest(Path(sys.argv[1])))
