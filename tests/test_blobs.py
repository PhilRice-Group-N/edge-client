import hashlib
import os
import stat

import pytest

from edge.storage.blobs import BlobStore


def test_identical_bytes_share_one_digest_path(tmp_path):
    blobs = BlobStore(tmp_path)
    first, second = blobs.put(b"pair"), blobs.put(b"pair")
    digest = hashlib.sha256(b"pair").hexdigest()
    assert first == second == digest
    assert blobs.path(digest) == tmp_path / "sha256" / digest[:2] / digest
    assert blobs.path(digest).read_bytes() == b"pair"
    assert len([p for p in (tmp_path / "sha256").rglob("*") if p.is_file()]) == 1
    assert list(blobs.tmp.iterdir()) == []


def test_stored_originals_are_read_only(tmp_path):
    blobs = BlobStore(tmp_path)
    mode = blobs.path(blobs.put(b"original")).stat().st_mode
    assert stat.S_IMODE(mode) & 0o222 == 0


@pytest.mark.parametrize("digest", ["../" + "a" * 61, "A" * 64, "a" * 63, "a" * 64 + "/x"])
def test_path_rejects_anything_but_a_lowercase_digest(tmp_path, digest):
    with pytest.raises(ValueError):
        BlobStore(tmp_path).path(digest)


def test_discard_partial_writes_removes_read_only_leftovers(tmp_path):
    blobs = BlobStore(tmp_path)
    leftover = blobs.tmp / "tmpabc"
    leftover.write_bytes(b"half")
    leftover.chmod(0o444)
    blobs.discard_partial_writes()
    assert list(blobs.tmp.iterdir()) == []


def test_new_directories_and_modes_are_synced_in_order(tmp_path, monkeypatch):
    from edge.storage import blobs as module

    events = []
    real_fsync = os.fsync
    monkeypatch.setattr(module, "_fsync_dir", lambda path: events.append(("dir", path)))
    monkeypatch.setattr(os, "fsync", lambda fd: (events.append(("fsync", None)), real_fsync(fd)))
    real_mode = module._make_read_only
    monkeypatch.setattr(
        module,
        "_make_read_only",
        lambda fd, path: (events.append(("mode", None)), real_mode(fd, path)),
    )

    root = tmp_path / "data" / "blobs"
    blobs = BlobStore(root)
    synced = {path for kind, path in events if kind == "dir"}
    assert {tmp_path, tmp_path / "data", root, root / "tmp"} <= synced

    events.clear()
    digest = blobs.put(b"original")
    final = blobs.path(digest)
    assert [kind for kind, _ in events if kind != "dir"] == ["mode", "fsync"]  # mode is durable
    assert {final.parent, root / "sha256", root} <= {p for kind, p in events if kind == "dir"}


def test_existing_blob_directory_is_synced_again(tmp_path, monkeypatch):
    from edge.storage import blobs as module

    blobs = BlobStore(tmp_path)
    digest = blobs.put(b"original")
    synced = []
    monkeypatch.setattr(module, "_fsync_dir", synced.append)
    blobs.put(b"original")
    assert synced == [blobs.path(digest).parent]


def test_mode_failure_aborts_without_publishing(tmp_path, monkeypatch):
    from edge.storage import blobs as module

    def refuse(fd, path):
        raise OSError("chmod refused")

    monkeypatch.setattr(module, "_make_read_only", refuse)
    blobs = BlobStore(tmp_path)
    with pytest.raises(OSError):
        blobs.put(b"original")
    assert not blobs.path(hashlib.sha256(b"original").hexdigest()).exists()
    assert list(blobs.tmp.iterdir()) == []
