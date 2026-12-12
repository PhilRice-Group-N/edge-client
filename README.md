# GrainVision edge-client

Electron-free edge software for the GrainVision rice chalkiness research station.

## Status

The local FastAPI service is a **synthetic foundation**. Its `/local` contract v0.1.0 is
accepted by Project Owner decision, with an explicit owner exception for the Shared Edge and kiosk-ui
reviewer agreement (see `edge/api/local/README.md`). The button-event transport stays provisional.
It provides no hardware capture, QC, inference, sync, or LAN access. The `edge/storage` library
(SQLite WAL, the SHA-256 blob store and the sync outbox; see `edge/storage/README.md`) exists,
but no `/local` route uses it until #6. The existing `kiosk-ui/` UI still uses mocks; its HTTP
client belongs to #9.

## Local edge service

Requires Python 3.12. From the repository root:

```bash
python3.12 -m venv .venv
. .venv/bin/activate
pip install --require-hashes -r requirements-dev.lock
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
Settings use the `GV_EDGE_` prefix; see `.env.example`. No secret setting exists in this issue.

The [accepted local contract](edge/api/local/README.md) maps all 18 `EdgeServices`
methods. `GET /local/openapi.json` serves its live schema. The committed snapshot is
`edge/api/local/openapi.json`. Every operation response is a stateless canned synthetic
fixture and carries `X-GrainVision-Fixture: synthetic`; health reports `dataSource: fixture`.
Submitting a fixture means queued for sync only, with no results or inference.

## Checks

```bash
ruff check . && ruff format --check .
pytest
python -m edge.api.local.openapi --check
```

To regenerate locks, install `pip-tools` inside `.venv`, then run
`pip-compile --generate-hashes --strip-extras --output-file=requirements.lock requirements.in`
and the same command with `requirements-dev.in` and `requirements-dev.lock`. Regenerate the
snapshot with `python -m edge.api.local.openapi --write` after an intentional contract change.

Python 3.12 compatibility with Raspberry Pi OS remains an EDGE-M3-01/02 open item.
