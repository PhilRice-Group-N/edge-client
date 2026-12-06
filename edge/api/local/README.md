# `/local` contract v0.1.0 (accepted)

The Project Owner accepted this contract on 2026-12-07 ([decision record](https://github.com/PhilRice-Group-N/edge-client/pull/21#issuecomment-7461403948)).
It was accepted under an explicit owner exception: the Shared Edge and kiosk-ui reviewer
agreement that #4 requires was requested and not received, and is waived for v0.1.0. Any change
needs a new contract version. The button-event transport stays provisional: #9 chooses between
polling and SSE, and SSE would require a contract revision. The paths are
unversioned `/local/...`; `info.version` carries `0.1.0`. All HTTP operations return
stateless synthetic fixtures. Mutations validate and discard input. There is no persistence,
capture, QC, inference, sync, or device-secret storage. Pair media are synthetic SVGs.

The response body is the resolved TypeScript method value. Void methods return 204 without a
body. `device.getRegistration` wraps its nullable value as `{device: null}`. Every operation
response except health has `X-GrainVision-Fixture: synthetic`. Errors use the existing
`ServiceErrorCode` values in `{ "error": { "code": "...", "message": "..." } }`.

| EdgeServices method | Transport | Path | Success | Fixture behavior |
|---|---|---|---|---|
| `device.getRegistration` | GET | `/local/device/registration` | 200 `{device:null}` | No registration persists |
| `device.listRegions` | GET | `/local/regions` | 200 `Region[]` | Same 17 regions as the UI mock; synthetic fixture |
| `device.register` | POST | `/local/device/register` | 201 `Device` | Echoes valid `regionId` in fixture device |
| `device.claim` | POST | `/local/device/claim` | 200 `Device` | Normalizes UUID; nil UUID is not found |
| `device.reset` | DELETE | `/local/device/registration` | 204 | No-op |
| `capture.capturePair` | POST | `/local/sessions/{sessionId}/pairs` | 201 `CapturePair` | Known session only; replace `fixture-pair-1` at index 1, otherwise append at index 2 |
| `capture.onButtonPress` | GET | `/local/capture/button-events?after=0` | 200 `ButtonEvents` | Empty polling result with caller cursor; polling/SSE choice remains with #9 |
| `sessions.create` | POST | `/local/sessions` | 201 `Session` | Trimmed fields and local-time sanitized storage label; no stored session |
| `sessions.deletePair` | DELETE | `/local/sessions/{sessionId}/pairs/{pairId}` | 200 `Session` | Known pair removed from canned response; unknown pair leaves it unchanged |
| `sessions.discard` | DELETE | `/local/sessions/{sessionId}` | 204 | Idempotent no-op for valid id |
| `submission.submit` | POST | `/local/sessions/{sessionId}/submit` | 200 `{queuedPairs:1,step:"queued"}` | Queue claim only; client emits `saving` before request and `queued` on success |
| `training.capturePair` | POST | `/local/training/pairs` | 201 `CapturePair` | Synthetic training pair |
| `training.stats` | GET | `/local/training/stats` | 200 `TrainingStats` | Zero counts |
| `settings.getTheme` | client-local | — | — | Synchronous browser `localStorage`; no HTTP endpoint |
| `settings.setTheme` | client-local | — | — | Synchronous browser `localStorage`; no HTTP endpoint |
| `settings.getConfig` | GET | `/local/settings/config` | 200 `EdgeConfig` | Canned configuration, `deviceSecretSet:false` |
| `settings.saveConfig` | PATCH | `/local/settings/config` | 204 | Validates then discards input; secret is write-only |
| `settings.localStats` | GET | `/local/settings/local-stats` | 200 `{pairsOnDisk:0}` | No local store yet |

Supporting routes: `GET /local/health`, `GET /local/media/pairs/{pairId}/{rgb|nir}` and
`GET /local/openapi.json`. All error statuses and DTOs are in the snapshot. Request IDs use
`[A-Za-z0-9_-]{1,64}`; device IDs are UUIDs; pair media URLs are root-relative.

Open review items: theme's client-local transport, explicit session ID for capture (the
TypeScript signature changes in #9), polling versus SSE in #9, and Python 3.12 on Raspberry
Pi OS (EDGE-M3-01/02).
