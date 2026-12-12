# GrainVision edge-client

Electron-free edge software for the GrainVision rice chalkiness research station.

## Status

The local FastAPI service is a **synthetic foundation**. Its `/local` contract v0.1.0 is
accepted by Project Owner decision, with an explicit owner exception for the Shared Edge and kiosk-ui
reviewer agreement (see `edge/api/local/README.md`). v0.2.0, which adds `GET /local/sync/status`,
and v0.3.0, which adds device credentials (#12), are proposed. The kiosk polls the button
events (#9). The service provides no hardware capture, inference or LAN access. Every capture
goes through Capture QC in the pinned `grainvision_core` before it is stored (`edge/qc`, #7): a
failed pair is rejected with `capture_qc_failed` and nothing is kept; the core's thresholds are
provisional until ai-model#3 approves them. Sessions, pairs and training captures persist in
`edge/storage` (SQLite WAL, the SHA-256 blob store and the sync outbox; see
`edge/storage/README.md`) from a synthetic capture backend (`edge/hal`). `edge/sync` uploads
submitted pairs to api-server's `/v1/edge` routes in their provisional BE-M4-02 wire format
(#13), verified end to end against a real api-server in Docker (`scripts/e2e_sync.py`), and
sends the device credential enrolled with `python -m edge.identity enroll` (`edge/identity`,
#12; see `edge/sync/README.md`). A pair syncs only under an api-server sample (`/local`
v0.4.0); capture works without one. The `kiosk-ui/` production build talks to this service
through its same-origin HTTP client (#9); its dev server, unit tests and mock build use
TypeScript mocks (see `kiosk-ui/README.md`).

## Local edge service

Requires Python 3.12 or 3.13. From the repository root:

```bash
python3.12 -m venv .venv
. .venv/bin/activate
# grainvision_core is a private ai-model release asset, not on PyPI; the lock pins its SHA-256.
gh release download v0.1.0 -R PhilRice-Group-N/ai-model -p 'grainvision_core-*.whl' -D vendor
pip install --require-hashes --find-links vendor -r requirements-dev.lock
pip install --no-deps -e .
cd kiosk-ui && npm ci && npm run build && cd ..
GV_EDGE_PORT=8010 python -m edge
```

The default is `127.0.0.1:8000`; use `GV_EDGE_PORT=8010` on a workstation where api-server
uses 8000. `grainvision-edge` runs the same entry point. `GET /local/health` reports the
bundle's availability. The built kiosk is served at `/` from the same origin. If the bundle
is absent, non-API paths return a build hint while `/local/health` still works.

`uvicorn edge.app:create_app --factory --host 127.0.0.1 --port 8010` is an alternative for
development; it bypasses the entry point's bind check. `GV_EDGE_LAN_ENABLED=true` is refused,
as is a non-loopback `GV_EDGE_HOST`. LAN access requires separate authorization and #10.
Settings use the `GV_EDGE_` prefix; see `.env.example`. No setting holds a secret: the device
token lives in `<data_dir>/identity/device.json` (mode 0600), enrolled at the console.

The [local contract](edge/api/local/README.md) maps all 19 `EdgeServices`
methods. `GET /local/openapi.json` serves its live schema. The committed snapshot is
`edge/api/local/openapi.json`. Every operation response carries `X-GrainVision-Fixture:
synthetic` except health and `sync.status` (`GET /local/sync/status`), which reports the real
outbox; health reports `dataSource: fixture`. Submitting means queued for sync only, with no
results or inference.

## Checks

```bash
ruff check . && ruff format --check .
pytest
python -m edge.api.local.openapi --check
```

To regenerate locks, install `pip-tools` inside `.venv`, then run
`pip-compile --generate-hashes --strip-extras --find-links vendor --output-file=requirements.lock requirements.in`
and the same command with `requirements-dev.in` and `requirements-dev.lock`. Regenerate the
snapshot with `python -m edge.api.local.openapi --write` after an intentional contract change.

Python 3.13 (Raspberry Pi OS / Debian 13): all locked runtime wheels exist for cp313 aarch64.
On the Pi use the system camera stack: `python3 -m venv --system-site-packages .venv`, then
install `requirements.lock` with `--require-hashes` as above.

Mode B legacy Pi capture (EDGE-M3-02 #15): `GV_EDGE_CAPTURE_BACKEND=legacy_pi`
(`edge/hal/legacy_pi.py`, settings in `.env.example`). The lights stay **disarmed** by
default, so captures are refused. Arming needs the relay wiring verified and a separate
lamp power line for OFF. Physical qualification is deferred to #34 (NOT EXECUTED).
