# `edge/sync`: SYNC_OUTBOX worker and `/v1/edge/sync` client (EDGE-M1-05 #8)

A background worker uploads each submitted capture pair from the `sync_outbox` (see
`edge/storage/README.md`): first both originals, then the `capture_pair_upload` event with
`run_id = null`. It is built against the documented contract and a fake server. It sends the
device credential enrolled with `edge/identity` (EDGE-M2-01 #12) as `X-Device-ID` /
`X-Device-Token`.

**The wire format is provisional.** `PUT /v1/edge/assets/{sha256}` comes from the backend
roadmap (WG-9), not the contracts doc, and the response envelopes are labelled illustrative.
The request body is the stored canonical payload plus `payload_sha256`, which covers the body
without itself (sorted keys, compact separators). EDGE-M2-02 #13 aligns all of it with the
api-server OpenAPI once that is frozen.

## Running it

| Setting | Meaning |
|---|---|
| `GV_EDGE_DATA_DIR` | Local storage the worker reads (default `<repo>/data`) |
| `GV_EDGE_SYNC_URL` | Starts the worker if a device is enrolled. `https://`, or `http://` on a loopback address only. Unset: entries stay queued |
| `GV_EDGE_SYNC_TIMEOUT_SECONDS` | Per request (default 30; connect is capped at 5) |
| `GV_EDGE_SYNC_BACKOFF_BASE_SECONDS`, `..._CAP_SECONDS` | Backoff (defaults 2 and 300) |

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
- **Acknowledged only on proof.** A row becomes `acknowledged` only on a `200` that echoes its
  `idempotency_key` and `payload_sha256`, with `durable_commit_verified` and
  `assets_checksum_verified` both `true`. Any other `200` is retried.
- **No startup recovery step.** If the server committed but the edge died or timed out before
  recording it, the next attempt resends the same request and the server answers
  `acknowledged_replay`.
- **Halting states.** A `409` sets `quarantined_conflict`, and a `400`/`422` or a missing
  or corrupt local blob sets `failed`. Both stop retries and keep the server's body in
  `server_response` for operator review. Releasing them is an operator action that does not
  exist yet.
- **Transient by default.** Timeouts, network errors, `5xx`, `401`/`403` (credentials are
  EDGE-M2-01), unverified `200`s and a local blob that cannot be read right now (e.g. locked
  by a scanner) keep the row `pending` with `last_error`.
- **Backoff.** Exponential with equal jitter: attempt *n* waits between *c*/2 and *c*, where
  *c* = min(cap, base·2ⁿ⁻¹).
- **A refused credential pauses sync.** `401`/`403` (revoked, expired, spoofed or mismatched)
  leaves the entry `pending` and stops the worker claiming entries; nothing is deleted or
  failed. Status reports `device: unauthorized`. Enroll the new credential and restart.
- **One worker per data directory.** Nothing claims rows across processes.
- Local data is never deleted.

## `GET /local/sync/status`

This route is added by the proposed `/local` contract v0.2.0 (the accepted version is v0.1.0).
It is a supporting route like `/local/health`, outside the `EdgeServices` mapping; the kiosk
method lands with #9. It returns real outbox state, with no fixture header:

- `counts`: `held` (waiting for submit), `queued`, `acknowledged`, `quarantinedConflict` and
  `failed`
- `device` (`unregistered`/`registered`/`unauthorized`, v0.3.0), `sync` (`enabled`/`disabled`)
  and `connection` (`unknown`/`online`/`offline`)
- `lastAcknowledgedAt`, `nextAttemptAt`, `lastError`
- `attention`: the halted entries
- `inference`: always `"none"`, so the kiosk shows queued-for-sync and never claims inference

## Fake server

`edge/sync/fake_server.py` is a test double of the documented behaviours, not the api-server.
It recomputes asset and payload digests, checks the asset list, and keeps receipts and
quarantine rows in SQLite so a killed client can resume against the same state. Faults are
consumed one per request: `asset_drop`, `sync_drop_before_commit`,
`sync_timeout_after_commit`, `sync_server_error`, `sync_unverified_ack` and
`sync_slow_after_commit` (a real-socket timeout). It also has an `offline` switch.

## Fault-injection results (QA-API-05)

Recorded 2026-12-12 on Windows 11 with Python 3.12: `pytest tests/test_sync_*.py` gave 74
passed, and 3 repeat runs were all green. A process kill keeps the OS page cache, so **this does
not prove power-loss safety**; that stays with the hardware procedure in
`edge/storage/README.md`.

| Fault | Test | Before the retry | After the retry |
|---|---|---|---|
| Network down (offline) | `test_offline_keeps_the_entry_queued_and_visible_then_resumes` | pending, `queued` visible, connection offline, not due again until backoff | acknowledged, 1 receipt |
| Connection drop before the server commit | `test_interrupted_attempts_retry_to_exactly_one_receipt[sync_drop_before_commit]` | pending, 0 receipts | acknowledged, 1 receipt |
| Asset upload dropped | `...[asset_drop]`, `test_asset_drop_never_reaches_the_sync_endpoint` | pending, sync not called | acknowledged, 1 receipt |
| Server 503 | `...[sync_server_error]` | pending, 0 receipts | acknowledged, 1 receipt |
| 200 without verification | `...[sync_unverified_ack]` | pending (server committed) | acknowledged (replay), 1 receipt |
| Timeout after the server commit (in process) | `test_timeout_after_server_commit_is_not_acknowledged_until_the_replay` | pending, 1 receipt | acknowledged (replay), 1 receipt, byte-identical bodies |
| Timeout after the server commit (real socket) | `test_real_socket_timeout_after_server_commit_resolves_by_replay` | pending, 1 receipt | acknowledged (replay), 1 receipt |
| Process kill: after the attempt commit, after the first asset, before the post, after the server commit, before the ack commit | `test_kill_mid_sync_resumes_without_duplicates_or_early_ack[*]` | pending, `retry_count` 1, backed off; 1 receipt only for the last two stages | acknowledged, exactly 1 receipt, no quarantine, `edge.storage.check` clean |
| Digest conflict (409) | `test_digest_conflict_quarantines_and_halts` | — | `quarantined_conflict`, server quarantine committed, no further attempts, shown in status |
| Validation error (422) | `test_validation_error_becomes_a_visible_failed_state` | — | `failed`, no further attempts, shown in status |

Two mutations were run as a check that the tests bite. Acknowledging any `200` fails 9 tests,
and dropping the attempt commit before I/O fails 13.
