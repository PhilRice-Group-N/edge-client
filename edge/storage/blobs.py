"""SHA-256 content-addressed store for immutable originals (ADR-2)."""

import hashlib
import os
import re
import tempfile
from pathlib import Path

DIGEST_RE = re.compile(r"[0-9a-f]{64}")


class BlobStore:
    """Files live at ``<root>/sha256/<first 2 hex>/<digest>``, read-only once stored."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.tmp = root / "tmp"
        self.tmp.mkdir(parents=True, exist_ok=True)

    def path(self, digest: str) -> Path:
        if not DIGEST_RE.fullmatch(digest):  # the digest becomes a path: block traversal
            raise ValueError("not a lowercase SHA-256 hex digest")
        return self.root / "sha256" / digest[:2] / digest

    def put(self, data: bytes) -> str:
        """Store ``data`` durably and return its digest. Identical bytes share one file."""
        digest = hashlib.sha256(data).hexdigest()
        final = self.path(digest)
        if final.exists():
            return digest
        final.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.tmp)
        try:
            with os.fdopen(fd, "wb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
            os.chmod(tmp, 0o444)
            try:
                os.replace(tmp, final)
            except OSError:
                if not final.exists():
                    raise
                _unlink(tmp)  # a concurrent writer stored the same bytes first (Windows)
        except BaseException:
            _unlink(tmp)
            raise
        _fsync_dir(final.parent)
        _fsync_dir(final.parent.parent)
        return digest

    def discard_partial_writes(self) -> None:
        """Delete interrupted writes. Call once at service start, before any writer runs."""
        for leftover in self.tmp.iterdir():
            _unlink(leftover)


def sha256_file(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _unlink(path: str | Path) -> None:
    try:
        os.chmod(path, 0o600)  # Windows refuses to delete read-only files
        os.unlink(path)
    except FileNotFoundError:
        pass


def _fsync_dir(path: Path) -> None:
    if os.name == "nt":  # Windows cannot open a directory for fsync; the Pi runs Linux
        return
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
