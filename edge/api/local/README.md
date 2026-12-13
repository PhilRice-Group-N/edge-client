# `/local` contract v0.1.0 (accepted), v0.2.0–v0.5.0 (proposed)

**v0.5.0 (proposed, EDGE-M1-08 #11, owner-authorized 2026-12-13)** builds on v0.4.0. A replay manifest must still
declare each pair's `synthetic` flag; `CapturePair.source` now reports `"synthetic"` or
`"genuine"` from that flag. The edge stores genuine replay pairs with their original
provenance and `capture_source: dataset_replay`, after Capture QC. This revision does not
assert usage rights for any dataset. The served schema carries `info.version` `0.5.0`.

**v0.4.0 (proposed, EDGE-M2-02 #13)** builds on v0.3.0 so pairs can sync to api-server, which
files every pair under a pre-registered sample. `sessions.create` takes an optional `sampleId`
(UUID; the TypeScript input gains `sampleId?: string | null`). The edge checks only its form: an
unknown sample surfaces as a `failed` sync entry, since OD-16 (offline lot registration) is
open and there is no local sample list yet. Capture never needs a sample, so offline capture
keeps working: a pair captured into a session without one (or a training pair without
`GV_EDGE_TRAINING_SAMPLE_ID`) is stored, and its sync entry becomes `failed`, data kept. The
served schema carries `info.version` `0.4.0`.

**v0.3.0 (proposed, EDGE-M2-01 #12)** builds on v0.2.0 for device credentials (OD-17 (a)).
Credentials are provisioned by the server and enrolled at the device console
(`python -m edge.identity enroll`, see `edge/identity`); the secret never crosses this API.
`device.getRegistration` returns the enrolled device once a region is chosen, and
`device.register` stores the region as a local filter (ADR-007), or returns 409 `invalid` if no
credential is enrolled; `device.reset` forgets that region but keeps the credential.
`device.claim` always returns 409 `invalid`. `settings.getConfig` reports the enrolled
`deviceId` and `deviceSecretSet`. `settings.saveConfig` no
longer accepts `deviceSecret` (the TypeScript signature drops it). `GET /local/sync/status` adds
`device`: `unregistered`, `registered` or `unauthorized` (the server refused the credential and
sync is paused with every entry kept). The served schema carries `info.version` `0.3.0`.

**v0.2.0 (proposed, EDGE-M1-05 #8)** adds one supporting route, `GET /local/sync/status`, which
reports the real outbox state (see `edge/sync/README.md`). Since EDGE-M1-06 #9 it is the kiosk's
`sync.status()` method (operation ID `sync_status`, was `local_syncStatus`), the 19th row below,
and the TypeScript `capture.capturePair` takes the session ID the path already carried. The served schema
now carries `info.version` `0.2.0` with `x-contract-status: proposed` and `x-accepted-version:
0.1.0`, and health reports `contractStatus: proposed`, until an owner decision covers it. The
rest of this page describes the accepted v0.1.0.

The Project Owner accepted this contract on 2026-12-07 ([decision record](https://github.com/PhilRice-Group-N/edge-client/pull/21#issuecomment-7461403948)).
It was accepted under an explicit owner exception: the Shared Edge and kiosk-ui reviewer
agreement that #4 requires was requested and not received, and is waived for v0.1.0. Any change
needs a new contract version. The button-event transport is polling (#9): the kiosk asks
`GET /local/capture/button-events` every 300 ms while a capture screen is open, so v0.1.0 needs no
revision (SSE would). The paths are
unversioned `/local/...`; `info.version` carried `0.1.0`. Since EDGE-M1-03 #6, sessions, pairs,
training captures, media and local stats persist in local storage (`edge/storage`) and come from
the capture backend (`edge/hal`): `GV_EDGE_CAPTURE_BACKEND=simulated` (default) or `replay`
(Mode A, `GV_EDGE_REPLAY_MANIFEST`). Under accepted v0.1.0, every pair was synthetic;
proposed v0.5.0 reports genuine replay pairs as genuine. Replaying genuine pairs still needs the owner's usage rights for that dataset (granted for
the legacy-pilot pairs on 2026-12-13). Device and settings operations still return fixtures and discard input. There is
no hardware capture, inference, or device-secret storage. Every capture passes Capture QC in the
pinned `grainvision_core` first (`edge/qc`, #7); a failed pair returns `422 capture_qc_failed`
with the causes in `message` and is not stored. Submitted pairs are queued for the
outbox worker (`edge/sync`, #8).

The response body is the resolved TypeScript method value. Void methods return 204 without a
body. `device.getRegistration` wraps its nullable value as `{device: null}`. Every operation
response has `X-GrainVision-Fixture: synthetic` except health and `sync.status`, which report
real state. Errors use the existing
`ServiceErrorCode` values in `{ "error": { "code": "...", "message": "..." } }`.

| EdgeServices method | Transport | Path | Success | Fixture behavior |
|---|---|---|---|---|
| `device.getRegistration` | GET | `/local/device/registration` | 200 `{device:null}` | No registration persists |
| `device.listRegions` | GET | `/local/regions` | 200 `Region[]` | Same 17 regions as the UI mock; synthetic fixture |
| `device.register` | POST | `/local/device/register` | 201 `Device` | Echoes valid `regionId` in fixture device |
| `device.claim` | POST | `/local/device/claim` | 200 `Device` | Normalizes UUID; nil UUID is not found |
| `device.reset` | DELETE | `/local/device/registration` | 204 | No-op |
| `capture.capturePair` | POST | `/local/sessions/{sessionId}/pairs` | 201 `CapturePair` | Persisted. Unknown session 404; submitted session or capture in progress 409 `invalid`; backend failure (e.g. replay digest mismatch) 503. A known `replacePairId` is retaken in its slot, otherwise the pair is appended |
| `capture.onButtonPress` | GET | `/local/capture/button-events?after=0` | 200 `ButtonEvents` | Presses with id > `after` from the backend (simulated presses in dev); a cursor past the end restarts at 0; the kiosk polls it (#9) |
| `sessions.create` | POST | `/local/sessions` | 201 `Session` | Persisted; trimmed fields and local-time sanitized storage label |
| `sessions.deletePair` | DELETE | `/local/sessions/{sessionId}/pairs/{pairId}` | 200 `Session` | Deletes the held pair and renumbers; unknown pair leaves the session unchanged; submitted or busy 409 |
| `sessions.discard` | DELETE | `/local/sessions/{sessionId}` | 204 | Deletes an unsubmitted session and its pairs (blobs stay); idempotent; a submitted session is kept |
| `submission.submit` | POST | `/local/sessions/{sessionId}/submit` | 200 `{queuedPairs,step:"queued"}` | Closes the session and releases its held outbox rows (the sync worker is #8); unknown, empty, submitted or busy 409; client emits `saving` before request and `queued` on success |
| `training.capturePair` | POST | `/local/training/pairs` | 201 `CapturePair` | Persisted in a hidden training session and queued for sync at once; busy or backend failure 504 `capture_timeout` |
| `training.stats` | GET | `/local/training/stats` | 200 `TrainingStats` | Stored training pair count and last capture time |
| `settings.getTheme` | client-local | — | — | Synchronous browser `localStorage`; no HTTP endpoint |
| `settings.setTheme` | client-local | — | — | Synchronous browser `localStorage`; no HTTP endpoint |
| `settings.getConfig` | GET | `/local/settings/config` | 200 `EdgeConfig` | Canned configuration, `deviceSecretSet:false` |
| `settings.saveConfig` | PATCH | `/local/settings/config` | 204 | Validates then discards input; secret is write-only |
| `settings.localStats` | GET | `/local/settings/local-stats` | 200 `{pairsOnDisk}` | Stored pair count |
| `sync.status` | GET | `/local/sync/status` | 200 `SyncStatus` | Real outbox state (v0.2.0/v0.3.0, proposed); no fixture header |

Supporting routes: `GET /local/health`, `GET /local/media/pairs/{pairId}/{rgb|nir}` and
`GET /local/openapi.json`. All error statuses and DTOs are in the snapshot. Request IDs use
`[A-Za-z0-9_-]{1,64}`; device IDs are UUIDs; pair media URLs are root-relative.

Pair media serve the stored original bytes with a sandboxing CSP. Pair and session IDs are UUIDs.

Open review items: theme's client-local transport and Python 3.12 on Raspberry Pi OS
(EDGE-M3-01/02).
