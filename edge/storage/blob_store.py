"""Immutable SHA-256 content-addressed media storage."""

from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Callable
from pathlib import Path


class BlobIntegrityError(ValueError):
    """Raised when a digest path contains bytes that do not match its name."""


class BlobStore:
    def __init__(
        self, root: str | Path, *, stage_hook: Callable[[str], None] | None = None
    ) -> None:
        self.root = Path(root)
        self.stage_hook = stage_hook

    def _stage(self, stage: str) -> None:
        if self.stage_hook is not None:
            self.stage_hook(stage)

    @staticmethod
    def digest(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def path_for(self, digest: str) -> Path:
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("digest must be a lowercase SHA-256 hex string")
        return self.root / digest[:2] / digest[2:4] / digest

    @staticmethod
    def _fsync_directory(directory: Path) -> None:
        if os.name == "nt":
            # Windows does not support opening directories for fsync via os.open.
            # FlushFileBuffers on a directory handle is not reliably supported either.
            return
        fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def put(self, data: bytes) -> str:
        digest = self.digest(data)
        target = self.path_for(digest)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            self.verify(digest)
            return digest
        fd, temporary = tempfile.mkstemp(prefix=".blob-", dir=target.parent)
        tmp_path = Path(temporary)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                self._stage("during_temp_write")
                handle.flush()
                os.fsync(handle.fileno())
            self._stage("after_temp_fsync")
            # Recheck after writing: another writer may have published this digest.
            if target.exists():
                self.verify(digest)
                return digest
            os.replace(tmp_path, target)
            self._stage("after_blob_write")
            try:
                target.chmod(0o444)
            except OSError:
                pass
            self._fsync_directory(target.parent)
            return digest
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

    def verify(self, digest: str) -> Path:
        path = self.path_for(digest)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise BlobIntegrityError(f"blob integrity check failed for {digest}")
        return path

    def read(self, digest: str) -> bytes:
        return self.verify(digest).read_bytes()
