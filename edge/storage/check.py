"""Read-only integrity check of a data directory.

Usage: ``python -m edge.storage.check <data_dir>``. Exits 1 when an invariant is broken.
Unreferenced blobs (left by a crash before the commit) are reported, never deleted.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

from grainvision_core import canonical_json_bytes
from sqlalchemy import exists, select, text
from sqlalchemy.orm import Session

from edge.storage import BLOB_DIR, DB_FILE
from edge.storage.blobs import BlobStore, sha256_file
from edge.storage.db import make_engine
from edge.storage.models import ImagePair, SyncOutbox


def stored_body_problem(body: str, payload_sha256: str) -> str:
    """Why a stored v1 sync body does not match its digest, or ``""``.

    The digest is ``sha256(canonical_json({event_type, payload}))`` (``edge.sync.payload``);
    recomputed here from the core so storage does not import the sync transport.
    """
    try:
        document = json.loads(body)
        event = {"event_type": document["event_type"], "payload": document["payload"]}
        digest = hashlib.sha256(canonical_json_bytes(event)).hexdigest()
    except (ValueError, KeyError, TypeError):
        return "body is not a sync request"
    if digest != payload_sha256 or document.get("payload_sha256") != payload_sha256:
        return "body does not match payload_sha256"
    return ""


def check(db: Session, blobs: BlobStore) -> tuple[list[str], list[Path]]:
    """Return (broken invariants, unreferenced blob files)."""
    problems = []
    integrity = db.execute(text("PRAGMA integrity_check")).scalar()
    if integrity != "ok":
        problems.append(f"sqlite integrity_check: {integrity}")

    referenced = set()
    for pair in db.scalars(select(ImagePair)):
        for digest in (pair.rgb_sha256, pair.nir_sha256):
            try:
                path = blobs.path(digest)
            except ValueError:
                problems.append(f"pair {pair.id}: malformed digest {digest!r}")
                continue
            referenced.add(path)
            if not path.exists():
                problems.append(f"pair {pair.id}: blob {digest} is missing")
            elif sha256_file(path) != digest:
                problems.append(f"pair {pair.id}: blob {digest} does not match its digest")

    has_outbox = exists().where(SyncOutbox.image_pair_id == ImagePair.id)
    no_outbox = select(ImagePair.id).where(~has_outbox)
    problems += [f"pair {pair_id}: no outbox row" for pair_id in db.scalars(no_outbox)]
    for row in db.scalars(select(SyncOutbox)):
        if row.payload is None:  # not claimed yet: the worker builds the body then
            continue
        # A v1 body carries its event digest; a pre-v1 body (0004 failed them) hashed itself.
        legacy = hashlib.sha256(row.payload.encode()).hexdigest() == row.payload_sha256
        if not legacy and stored_body_problem(row.payload, row.payload_sha256 or ""):
            problems.append(f"outbox {row.idempotency_key}: payload does not match payload_sha256")

    stored = (blobs.root / "sha256").glob("*/*")
    return problems, sorted(path for path in stored if path not in referenced)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("data_dir", type=Path)
    data_dir = parser.parse_args(argv).data_dir
    if not (data_dir / DB_FILE).is_file():
        print(f"no database at {data_dir / DB_FILE}", file=sys.stderr)
        return 1
    engine = make_engine(data_dir / DB_FILE, read_only=True)
    try:
        with Session(engine) as db:
            problems, unreferenced = check(db, BlobStore(data_dir / BLOB_DIR, create=False))
    finally:
        engine.dispose()
    for problem in problems:
        print(f"FAIL {problem}")
    size = sum(path.stat().st_size for path in unreferenced)
    print(f"{len(problems)} problem(s); {len(unreferenced)} unreferenced blob(s), {size} bytes")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
