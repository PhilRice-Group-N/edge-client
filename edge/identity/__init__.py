"""Device credential storage for the approved device-auth protocol (EDGE-M2-01 #12, OD-17 (a)).

The server provisions each credential (api-server ``scripts/provision_device.py``); no HTTP route
returns a secret. The operator enters it at the device console (``python -m edge.identity``), so
the token never passes through the browser. The edge stores the token itself, never a hash, and
sends it as ``X-Device-Token`` next to ``X-Device-ID``.

The file lives at ``<data_dir>/identity/device.json``: written atomically, mode 0600 in a 0700
directory, and refused on POSIX if group or others can read it. Nothing here logs the token.
"""

import base64
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

from pydantic import SecretStr

TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{43}")  # base64url(32 bytes), no padding
POSIX = os.name == "posix"


def credential_path(data_dir: Path) -> Path:
    return Path(data_dir) / "identity" / "device.json"


def validate_device_id(value: str) -> str:
    """The canonical (lowercase, hyphenated) UUID the server issued."""
    try:
        parsed = UUID(value.strip())
    except (AttributeError, ValueError):
        raise ValueError("the device ID must be a UUID") from None
    return str(parsed)


def validate_token(value: str) -> str:
    """The provisioned token: base64url of 32 random bytes without padding (43 characters)."""
    if not isinstance(value, str) or not TOKEN_RE.fullmatch(value):
        raise ValueError("the device token must be 43 base64url characters")
    raw = base64.urlsafe_b64decode(value + "=")
    if base64.urlsafe_b64encode(raw).rstrip(b"=").decode() != value:  # non-canonical last char
        raise ValueError("the device token must be 43 base64url characters")
    return value


@dataclass(frozen=True)
class Credential:
    device_id: str
    token: SecretStr = field(repr=False)

    @classmethod
    def parse(cls, device_id: str, token: str) -> "Credential":
        return cls(validate_device_id(device_id), SecretStr(validate_token(token)))


def load(data_dir: Path) -> Credential | None:
    """The stored credential, or None if the device has not been enrolled."""
    path = credential_path(data_dir)
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    if POSIX and stat.st_mode & 0o077:
        raise PermissionError(f"{path} is readable by others: run chmod 600 on it")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        return Credential.parse(document["device_id"], document["token"])
    except (ValueError, KeyError, TypeError):
        # The message names the file only: the exception chain could carry the token.
        raise ValueError(f"{path} is not a valid device credential; enroll again") from None


def _write_atomic(path: Path, document: dict) -> None:
    """Write JSON as 0600 in a 0700 directory: temp file, fsync, rename, fsync the directory."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if POSIX:
        os.chmod(path.parent, 0o700)  # mkdir leaves an existing, looser directory as it was
    tmp = path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(document, handle)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    if POSIX:
        dir_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)


def save(data_dir: Path, credential: Credential) -> Path:
    """Replace the stored credential atomically."""
    path = credential_path(data_dir)
    _write_atomic(
        path, {"device_id": credential.device_id, "token": credential.token.get_secret_value()}
    )
    return path


def region_path(data_dir: Path) -> Path:
    return Path(data_dir) / "identity" / "region.json"


def load_region(data_dir: Path) -> str | None:
    """The kiosk's region filter (ADR-007: a filter only, not part of the device credential).

    None if unset or unreadable: the kiosk then asks for the region again.
    """
    try:
        region_id = json.loads(region_path(data_dir).read_text(encoding="utf-8"))["region_id"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return region_id if isinstance(region_id, str) else None


def save_region(data_dir: Path, region_id: str) -> None:
    _write_atomic(region_path(data_dir), {"region_id": region_id})


def clear_region(data_dir: Path) -> None:
    region_path(data_dir).unlink(missing_ok=True)


def clear(data_dir: Path) -> bool:
    """Delete the stored credential. Return False if there was none."""
    path = credential_path(data_dir)
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    return True
