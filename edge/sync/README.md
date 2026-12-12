# `edge/sync`: SYNC_OUTBOX worker and api-server `/v1/edge` client (EDGE-M1-05 #8, EDGE-M2-02 #13)

A background worker uploads each submitted capture pair from the `sync_outbox` (see
`edge/storage/README.md`): first both originals, then the `capture_pair_upload` event. It
sends the device credential enrolled with `edge/identity` (EDGE-M2-01 #12) as `X-Device-ID` /
`X-Device-Token`.

## Wire format (api-server BE-M4-02, provisional)

Aligned with api-server `5d3fe6b` (BE-M4-02, api-server#18) and verified end to end against
`294bd00`. **That contract is provisional, not frozen** (api-server#12 BE-M3-01 is open); a
change there means a change here.

1. `PUT /v1/edge/assets/{sha256}?role=rgb|nir` with the original's bytes and the image type
   sniffed from them (`image/png`, `image/tiff`, `image/jpeg`; SVG placeholders are sent as
   `image/svg+xml` and the server refuses them with `415`). `201` stored, `200` already stored.
2. `POST /v1/edge/sync` with `{event_type: "capture_pair_upload", idempotency_key,
   payload_sha256, payload}` (`edge/sync/payload.py`). The payload maps the stored pair:

   | Server field | From |
   |---|---|
   | `session_id` | the local session id; for training pairs a UUIDv5 of device, sample, source and the local training session's start, so the server sees one device-owned session per combination |
   | `sample_id` | the sample the pair was captured under (`/local` v0.4.0) |
   | `device_id` | the enrolled credential |
   | `capture_source`, `image_pair_id`, `captured_at`, `rgb_sha256`, `nir_sha256` | the pair |
   | `session_started_at` | the local session's `created_at` |
   | `frame_index` | the pair's slot − 1 |
   | `pairing_method` | `sequential_capture` |
   | `camera_telemetry` | `exposure_us`, `analogue_gain_milli` (the server forbids floats), `illumination`, `is_synthetic`, and `edge_qc` (`status`, `causes`) |

   `payload_sha256 = sha256(canonical_json({event_type, payload}))` with the core's canonical
   JSON (sorted keys, compact, unescaped UTF-8), UUIDs lowercase, times in UTC with `Z`, no
   floats. `tests/test_sync_contract.py` checks it against api-server's own vector
   (`tests/contracts/edge_sync_vectors.json`, source commit alongside).
3. The body is built and stored at the row's first claim, in the attempt's commit, because it
   names the device and capture works before enrollment. Every retry resends those bytes.

## Running it

| Setting | Meaning |
|---|---|
| `GV_EDGE_DATA_DIR` | Local storage the worker reads (default `<repo>/data`) |
| `GV_EDGE_SYNC_URL` | Starts the worker if a device is enrolled. `https://`, or `http://` on a loopback address only. Unset: entries stay queued |
| `GV_EDGE_SYNC_TIMEOUT_SECONDS` | Per request (default 30; connect is capped at 5) |
| `GV_EDGE_SYNC_BACKOFF_BASE_SECONDS`, `..._CAP_SECONDS` | Backoff (defaults 2 and 300) |
| `GV_EDGE_TRAINING_SAMPLE_ID` | api-server sample for training pairs; unset, training pairs are stored but fail to sync (shortcut until OD-16) |

Against the fake server:

```bash
python -m edge.sync.fake_server --db fake-sync.sqlite3 --port 8020
# the fake server's synthetic credential (edge/sync/fake_server.py)
echo AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8 | \
  python -m edge.identity enroll --device-id 0b5e1c1a-5f6e-4c1d-9a51-5e7d3c9b2a10
GV_EDGE_PORT=8010 GV_EDGE_SYNC_URL=http://127.0.0.1:8020 python -m edge
curl http://127.0.0.1:8010/local/sync/status
```

Submitting a session (`POST /local/sessions/{sessionId}/submit`) and capturing a training pair
(`POST /local/training/pairs`) wake the worker at once. A writer in another process is picked
up at the worker's next idle poll (30 s).

## Guarantees

- **Attempt first, then I/O.** Each step commits `retry_count + 1`, `last_attempt_at` and the
  next backoff before any network I/O. A kill mid-request leaves the entry `pending` and
  already backed off, so a crash loop cannot hammer the server. After a transient failure the
  backoff is set again from when the attempt ended, so a slow timeout never leads to an
  immediate retry.
- **Same bytes on every retry.** The body is derived only from the stored row, so the key and
  digest never change.
- **Acknowledged only on proof.** A row becomes `acknowledged` only on a `201 committed` or
  `200 acknowledged_replay` receipt that echoes this device, its `idempotency_key`,
  `payload_sha256`, `image_pair_id` and `event_type`, with `durable_commit_verified` and
  `assets_checksum_verified` both `true`. The word must match the HTTP status, every echo
  must be a string, and only the UUID echoes (`device_id`, `image_pair_id`) are compared
  without case. Any other `2xx` is retried.
- **No startup recovery step.** If the server committed but the edge died or timed out before
  recording it, the next attempt resends the same request and the server answers
  `acknowledged_replay`.
- **Halting states.** A `409` sets `quarantined_conflict` (`idempotency_digest_conflict`, which
  the server also quarantines, or `immutable_record`). A `400`/`403`/`413`/`415`/`422`, a
  missing or corrupt local blob, or a pair that cannot be mapped (no sample) sets `failed`.
  A `403` on the sync post is about the entry (e.g. another device's session): device auth
  only answers `401`. A pair stored without a sample (OD-16 is open, so capture never needs
  one) fails here too, its data kept. Both stop retries and keep the server's body in
  `server_response` for operator review. Releasing them is an operator action that does not
  exist yet.
- **Transient by default.** Timeouts, network errors, `5xx`, unverified `200`s and a local blob that cannot be read right now (e.g. locked
  by a scanner) keep the row `pending` with `last_error`.
- **Backoff.** Exponential with equal jitter: attempt *n* waits between *c*/2 and *c*, where
  *c* = min(cap, base·2ⁿ⁻¹).
- **A refused credential pauses sync.** `401` (revoked, expired, spoofed or mismatched), or
  a `403` on an asset upload (an asset has no owner, so it is about the device), leaves the entry `pending` and stops the worker claiming entries; nothing is deleted or
  failed. Status reports `device: unauthorized`. Enroll the new credential and restart.
- **One worker per data directory.** Nothing claims rows across processes.
- Local data is never deleted.

## `GET /local/sync/status`

This route is added by the proposed `/local` contract v0.2.0 (the accepted version is v0.1.0).
Since #9 it is the kiosk's `sync.status()` method (operation ID `sync_status`), shown as the
Settings "Sync queue" row. It returns real outbox state, with no fixture header:

- `counts`: `held` (waiting for submit), `queued`, `acknowledged`, `quarantinedConflict` and
  `failed`
- `device` (`unregistered`/`registered`/`unauthorized`, v0.3.0), `sync` (`enabled`/`disabled`)
  and `connection` (`unknown`/`online`/`offline`)
- `lastAcknowledgedAt`, `nextAttemptAt`, `lastError`
- `attention`: the halted entries
- `inference`: always `"none"`, so the kiosk shows queued-for-sync and never claims inference

## Fake server

`edge/sync/fake_server.py` is a test double of api-server's wire format, not the api-server:
it does no image probing, QC or sample registry. It recomputes asset and event digests, checks
the body's keys, the caller's device and the uploaded assets, and keeps receipts and
quarantine rows in SQLite so a killed client can resume against the same state. Faults are
consumed one per request: `asset_drop`, `sync_drop_before_commit`,
`sync_timeout_after_commit`, `sync_server_error`, `sync_unverified_ack` and
`sync_slow_after_commit` (a real-socket timeout). It also has an `offline` switch.

## Fault-injection results (QA-API-05)

Recorded 2026-12-12 on Windows 11 with Python 3.12 against the fake server; rerun for the v1
wire format (#13): `pytest tests/test_sync_*.py` gave 121 passed. A process kill keeps the OS page cache, so **this does
not prove power-loss safety**; that stays with the hardware procedure in
`edge/storage/README.md`.

| Fault | Test | Before the retry | After the retry |
|---|---|---|---|
| Network down (offline) | `test_offline_keeps_the_entry_queued_and_visible_then_resumes` | pending, `queued` visible, connection offline, not due again until backoff | acknowledged, 1 receipt |
| Connection drop before the server commit | `test_interrupted_attempts_retry_to_exactly_one_receipt[sync_drop_before_commit]` | pending, 0 receipts | acknowledged, 1 receipt |
| Asset upload dropped | `...[asset_drop]`, `test_asset_drop_never_reaches_the_sync_endpoint` | pending, sync not called | acknowledged, 1 receipt |
| Server 503 | `...[sync_server_error]` | pending, 0 receipts | acknowledged, 1 receipt |
| `201` without verification | `...[sync_unverified_ack]` | pending (server committed) | acknowledged (replay), 1 receipt |
| Timeout after the server commit (in process) | `test_timeout_after_server_commit_is_not_acknowledged_until_the_replay` | pending, 1 receipt | acknowledged (replay), 1 receipt, byte-identical bodies |
| Timeout after the server commit (real socket) | `test_real_socket_timeout_after_server_commit_resolves_by_replay` | pending, 1 receipt | acknowledged (replay), 1 receipt |
| Process kill: after the attempt commit, after the first asset, before the post, after the server commit, before the ack commit | `test_kill_mid_sync_resumes_without_duplicates_or_early_ack[*]` | pending, `retry_count` 1, backed off; 1 receipt only for the last two stages | acknowledged, exactly 1 receipt, no quarantine, `edge.storage.check` clean |
| Digest conflict (409) | `test_digest_conflict_quarantines_and_halts` | — | `quarantined_conflict`, server quarantine committed, no further attempts, shown in status |
| Validation error (422) | `test_validation_error_becomes_a_visible_failed_state` | — | `failed`, no further attempts, shown in status |

Mutations were run as a check that the tests bite. For #8, acknowledging any `200` failed 9
tests and dropping the attempt commit before I/O failed 13. For #13, skipping the receipt check
(any `200`/`201` acknowledges) fails 22 of the client, contract and worker tests.

## End to end against a real api-server (#13 acceptance)

```bash
# an api-server checkout with its core wheel in vendor/ (see its README); Docker is required:
# its blob store needs POSIX directory fsync, which Windows refuses
python scripts/e2e_sync.py --api-server ../api-server
```

It builds the api-server's own image, runs it on a free loopback port with a throwaway SQLite
database, seeds synthetic rows (`scripts/e2e/api_server_seed.py`), runs
`tests/test_api_server_sync.py` and `tests/test_api_server_auth.py`, prints the edge and
api-server commits, and removes the container.

Recorded 2026-12-12 on Windows 11, Python 3.12.10, Docker 29.6.2, against api-server
`294bd001e78934015596a4fb3bdaa1080ca51c29` (image
`sha256:c428bb01a895d33139b08ec8aa9207f5ca8cb9450e28627f1b6e6edddc4d5812`): 11 passed.

| Acceptance | Test | Result |
|---|---|---|
| Pairs appear under the correct device | `test_a_pair_lands_under_the_device_and_an_identical_replay_returns_200` | `201`; server pair `ingested_via edge_sync` by the device, session under the sample |
| Identical replay returns `200`, no duplicates | same test | `200` replay; one inbox row, one pair |
| A `409` is quarantined on both sides | `test_a_changed_payload_under_the_same_key_is_quarantined_on_both_sides` | local `quarantined_conflict`; server `sync_conflicts` row `pending`; retries halt |
| An interrupted upload is never acknowledged; disconnect then reconnect | `test_disconnect_and_an_interrupted_upload_never_ack_and_reconnect_delivers_once` | offline: `pending`; response cut after the server commit: `pending`; reconnect: `200` replay, one receipt |
| Training pairs | `test_training_pairs_land_in_a_device_owned_session_under_the_training_sample` | device-owned session under the training sample |
| `GET /v1/edge/samples` | `test_the_device_lists_the_seeded_samples` | both seeded samples listed (client method only; no local cache until OD-16) |
| Unknown sample surfaces as `422` | `test_an_unknown_sample_fails_visibly_with_missing_dependency` | `422 missing_dependency`; local `failed` with the body kept; nothing stored server-side |

The server's rows are read directly from its SQLite database in the container. Not covered:
PostgreSQL, the kiosk UI (#9), real hardware, and a process kill against the real server (the
kill tests run against the fake server).
