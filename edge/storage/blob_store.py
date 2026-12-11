"""Immutable SHA-256 content-addressed media storage."""

from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

if os.name == "nt":
    import ctypes
    import msvcrt
else:
    import fcntl


class BlobIntegrityError(ValueError):
    """Raised when a digest path contains bytes that do not match its name.

    Writes fail closed on corruption: ``put`` does not replace or delete an
    unexpected existing object, preserving evidence and avoiding unsafe repair.
    Operators must explicitly quarantine/repair the store out of band.
    """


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
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateFileW.restype = ctypes.c_void_p
            handle = kernel32.CreateFileW(
                str(directory),
                0x40000000,  # GENERIC_WRITE
                0x00000001 | 0x00000002 | 0x00000004,  # share read/write/delete
                None,
                3,  # OPEN_EXISTING
                0x02000000,  # FILE_FLAG_BACKUP_SEMANTICS
                None,
            )
            invalid_handle = ctypes.c_void_p(-1).value
            if handle in (None, invalid_handle):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                if not kernel32.FlushFileBuffers(ctypes.c_void_p(handle)):
                    raise ctypes.WinError(ctypes.get_last_error())
            finally:
                kernel32.CloseHandle(ctypes.c_void_p(handle))
            return
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        fd = os.open(directory, flags)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _ensure_directories(self, directory: Path) -> None:
        missing: list[Path] = []
        ancestor = self.root
        while not ancestor.exists():
            missing.append(ancestor)
            ancestor = ancestor.parent
        for item in reversed(missing):
            item.mkdir(exist_ok=True)
            self._fsync_directory(item.parent)

        directories = [self.root]
        for part in directory.relative_to(self.root).parts:
            directories.append(directories[-1] / part)
        for item in directories:
            item.mkdir(exist_ok=True)
            # Flush even when already present: a concurrent process may have
            # created the entry and not yet made its parent durable.
            self._fsync_directory(item.parent)

    @contextmanager
    def _digest_lock(self, digest: str) -> Iterator[None]:
        lock_dir = self.root / ".locks"
        lock_dir.mkdir(parents=True, exist_ok=True)
        # A fixed 256-lock stripe set bounds inode use regardless of blob count.
        # Different digests in one shard may serialize, which is harmless.
        lock_path = lock_dir / f"{digest[:2]}.lock"
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"\0")
                os.fsync(fd)
            if os.name == "nt":
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                if os.name == "nt":
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def put(self, data: bytes) -> str:
        """Persist bytes immutably; corrupted existing digest paths fail closed."""
        digest = self.digest(data)
        target = self.path_for(digest)
        self._ensure_directories(target.parent)
        with self._digest_lock(digest):
            if target.exists():
                self.verify(digest)
                if target.stat().st_mode & 0o222:
                    self._persist_readonly(target)
                return digest
            fd, temporary = tempfile.mkstemp(prefix=".blob-", dir=target.parent)
            tmp_path = Path(temporary)
            try:
                with os.fdopen(fd, "wb") as handle:
                    midpoint = len(data) // 2
                    handle.write(data[:midpoint])
                    self._stage("during_temp_write")
                    handle.write(data[midpoint:])
                    handle.flush()
                    os.fsync(handle.fileno())
                    self._stage("after_temp_fsync")
                    tmp_path.chmod(0o444)
                    os.fsync(handle.fileno())
                    self._stage("after_readonly_fsync")
                # The per-digest OS lock makes this check and replace race-free.
                if target.exists():
                    self.verify(digest)
                    if target.stat().st_mode & 0o222:
                        self._persist_readonly(target)
                    return digest
                os.replace(tmp_path, target)
                self._stage("after_replace")
                self._fsync_directory(target.parent)
                self._stage("after_directory_fsync")
                return digest
            finally:
                if tmp_path.exists():
                    try:
                        tmp_path.chmod(0o600)
                    except OSError:
                        pass
                    try:
                        tmp_path.unlink(missing_ok=True)
                    except OSError:
                        pass

    def verify(self, digest: str) -> Path:
        path = self.path_for(digest)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise BlobIntegrityError(f"blob integrity check failed for {digest}")
        return path

    @staticmethod
    def _persist_readonly(path: Path) -> None:
        fd = os.open(path, os.O_RDWR)
        try:
            path.chmod(0o444)
            os.fsync(fd)
        finally:
            os.close(fd)

    def read(self, digest: str) -> bytes:
        return self.verify(digest).read_bytes()
