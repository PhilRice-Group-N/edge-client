"""SHA-256 content-addressed store for immutable originals (ADR-2)."""

import hashlib
import os
import re
import tempfile
from pathlib import Path

DIGEST_RE = re.compile(r"[0-9a-f]{64}")


class BlobStore:
    """Files live at ``<root>/sha256/<first 2 hex>/<digest>``, read-only once stored."""

    def __init__(self, root: Path, *, create: bool = True) -> None:
        self.root = root
        self.tmp = root / "tmp"
        if create:
            makedirs_durable(self.tmp)

    def path(self, digest: str) -> Path:
        if not DIGEST_RE.fullmatch(digest):  # the digest becomes a path: block traversal
            raise ValueError("not a lowercase SHA-256 hex digest")
        return self.root / "sha256" / digest[:2] / digest

    def put(self, data: bytes) -> str:
        """Store ``data`` durably and return its digest. Identical bytes share one file."""
        digest = hashlib.sha256(data).hexdigest()
        final = self.path(digest)
        if final.exists():
            _fsync_dir(final.parent)  # an earlier crash may have left the entry unsynced
            return digest
        makedirs_durable(final.parent)
        fd, tmp = tempfile.mkstemp(dir=self.tmp)
        try:
            with os.fdopen(fd, "wb") as file:
                file.write(data)
                file.flush()
                _make_read_only(file.fileno(), tmp)  # before the fsync, so the mode is durable
                os.fsync(file.fileno())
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
        return digest

    def discard_partial_writes(self) -> None:
        """Delete interrupted writes. Call once at service start, before any writer runs."""
        for leftover in self.tmp.iterdir():
            _unlink(leftover)


def makedirs_durable(path: Path) -> None:
    """Create ``path`` and fsync every new directory plus the existing parent that links them."""
    created = []
    existing = path
    while not existing.exists():
        created.append(existing)
        existing = existing.parent
    for directory in reversed(created):
        directory.mkdir(exist_ok=True)
    for directory in created:
        _fsync_dir(directory)
    if created:
        _fsync_dir(existing)


def sha256_file(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _make_read_only(fd: int, path: str) -> None:
    if hasattr(os, "fchmod"):
        os.fchmod(fd, 0o444)
    else:  # Windows
        os.chmod(path, 0o444)


def _unlink(path: str | Path) -> None:
    try:
        os.chmod(path, 0o600)  # Windows refuses to delete read-only files
    except OSError:
        pass
    try:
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
