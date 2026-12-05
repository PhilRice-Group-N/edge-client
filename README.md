# GrainVision edge-client

Electron-free edge software for the GrainVision rice chalkiness research station.

**Status:** initial branch only. No application code yet.

The first planned work is the touchscreen operator UI with mock services ([EDGE-UI-01, #1](https://github.com/PhilRice-Group-N/edge-client/issues/1)). It waits on the ADR-1 Amendment A1 approvals in [project-blueprint#1](https://github.com/PhilRice-Group-N/project-blueprint/pull/1) and [documentation-and-architecture#17](https://github.com/PhilRice-Group-N/documentation-and-architecture/pull/17).

Planned layout, per `project-blueprint`:

- `kiosk-ui/`: React + TypeScript + Vite operator UI, served as a static bundle and shown in Chromium `--kiosk`
- `edge/`: local Python FastAPI edge service (later phase)
- `deploy/`: `systemd` units (later phase)
