# `edge/storage`: local persistence (EDGE-M1-02 #5)

SQLAlchemy 2 + Alembic on SQLite WAL, a SHA-256 content-addressed blob store, and the
`sync_outbox` table (ADR-2). The `/local` session, pair and training routes use it (#6), and the
outbox worker (`edge/sync`, #8) and `GET /local/sync/status` read it. Migration 0002 adds
`capture_sessions.submitted_at`, `image_pairs.position` (a retake keeps its slot) and
`image_pairs.provenance` (replay keeps the original capture record under `original` and its own
metadata under `replay`). Migration 0003 adds the outbox worker state.

**The schema is proposed.** It is edge-owned but must stay aligned with the contracts ERD, so it
needs Shared Edge approval before it is final.

## Layout

```
<data_dir>/edge.sqlite3                SQLite, journal_mode=WAL, synchronous=FULL, foreign_keys=ON
<data_dir>/blobs/sha256/<ab>/<digest>  immutable originals, mode 0444
<data_dir>/blobs/tmp/                  in-flight writes; emptied at startup
```

`open_storage(data_dir)` is the startup path: it migrates the database to head and discards
interrupted blob writes. Call it once, before any writer runs.

## Guarantees

- **Blob first, then one commit.** `record_pair` stores both originals (temp file, chmod
  0444, fsync, rename, then fsync of every new directory), then inserts the image pair and its outbox row in one
  transaction. A crash leaves at most an unreferenced blob, never a row without its blob.
- **Identical bytes, one file.** The path is the digest; a second write of the same bytes is a
  no-op.
- **`synchronous=FULL`.** WAL's usual `NORMAL` can lose the last commits on power loss.
- **`capture_source`** is limited to the contract values (`dataset_replay`, `legacy_rpi_noir`,
  `pi5_conveyor_v2`) by a CHECK constraint. Synthetic data is marked by `is_synthetic`, which
  every writer must set.
- **Held outbox rows.** `next_attempt_at` NULL means held: the pair waits until the operator
  submits the session, so pairs deleted or retaken during review are never uploaded. Training
  pairs pass `held=False`. The worker (`edge/sync`) picks only `pending` rows with
  `next_attempt_at <= now`.
- **Outbox statuses.** `pending`, `acknowledged`, `quarantined_conflict` (409) and `failed`
  (400/403/413/415/422, a missing or corrupt local blob, or a pair that cannot be mapped;
  migration 0003). The last two halt retries; `server_response` keeps the server's body for
  operator review. See `edge/sync/README.md`.
- **Samples (migration 0004, #13).** A session may name its pre-registered api-server
  `sample_id`, and each pair pins the sample it was captured under (the session's, or
  `GV_EDGE_TRAINING_SAMPLE_ID` for training pairs). A capture without one is refused before
  the camera fires.
- **Stable payload.** The outbox row's `payload` and `payload_sha256` stay NULL until the sync
  worker first claims the row: the body names the device, which may not be enrolled at capture.
  That claim stores the exact `/v1/edge/sync` body and its event digest in the same commit as
  the attempt, before any byte is sent, so every retry sends an identical request. Migration
  0004 marked the rows still pending with the pre-v1 body `failed`; their data stays.

Not here: the sync transport (`edge/sync`), retention and cleanup (local data is never deleted
before a verified acknowledgement), and the DEVICES, ASSETS, JOB_QUEUE and run tables.

## Integrity check

```bash
python -m edge.storage.check <data_dir>
```

It is read-only. It fails (exit 1) when SQLite's `integrity_check` fails, a pair's blob is
missing or does not match its digest, a pair has no outbox row, or a stored outbox body does
not match `payload_sha256` (a v1 body by its event digest, a pre-v1 one by its bytes). It reports unreferenced blobs with their total size but never deletes
them. The crash-injection tests use the same check.

## Migrations

`migrate()` runs Alembic in code. From the repository root the CLI also works, for example to
add a revision:

```bash
alembic -x db=<scratch>.sqlite3 upgrade head
alembic -x db=<scratch>.sqlite3 revision --autogenerate -m "describe the change"
```

`render_as_batch=True` lets SQLite migrations alter tables and constraints. Once a device
holds real data, change the schema only through new revisions.

## Tests and their limits

`tests/test_crash.py` kills a child process (`os._exit`) at each write stage: before the file
fsync, before and after the rename, between the two blobs, and before and after the commit.
Then it restarts the store, checks the invariants, and retakes the same capture. A process kill
keeps the OS page cache, so **it does not prove power-loss safety.**

### Power-cut procedure (for the hardware issues, EDGE-M3-02 #15 / EDGE-M3-03 #16)

1. Run a script that captures synthetic pairs in a loop through `record_pair`.
2. Cut power without shutting down, at random points, at least 20 times.
3. After each boot, start the service (or call `open_storage`) and run
   `python -m edge.storage.check <data_dir>`. Record the output as evidence.

Any `FAIL` line is a defect. Unreferenced blobs are expected.

### Storage hardware

Software fsync cannot help if the medium acknowledges writes it has not persisted. Cheap SD
cards often do. Use a reputable high-endurance SD card or a USB SSD on the Pi, and ideally a
UPS HAT. This is unmeasured: no Raspberry Pi results exist yet.
