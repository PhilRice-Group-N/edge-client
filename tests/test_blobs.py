import hashlib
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
