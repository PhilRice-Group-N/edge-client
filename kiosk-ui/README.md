# GrainVision Edge: kiosk UI

Electron-free, touchscreen operator UI for the edge device. Screens talk to the `EdgeServices` interface (`src/services/types.ts`) through the store, never directly. It has two implementations, chosen at build time:

- **HTTP** (`src/services/http/`): same-origin calls to the edge service's `/local` API. The production build uses it; the edge service serves `dist/` at `/`.
- **Mock** (`src/services/mock/`): typed mocks with synthetic data, for development and tests. No backend, camera or credentials are needed.

The `npm run dev`, Vitest and `--mode mock` builds use the mocks; `npm run build` and `--mode http` use HTTP. The production bundle contains no mock code (`npm run size` checks it).

## Run locally

```bash
cd kiosk-ui
npm ci
npm run dev        # mocks, http://localhost:5180
npm run dev:http   # same UI against the edge service; :5180 forwards /local to GV_EDGE_URL (default http://127.0.0.1:8010)
```

For the real thing, build and let the edge service serve it: `npm run build`, then `python -m edge` from the repo root.

Ports are fixed (`strictPort`). The app uses hash routing and `base: './'`.

## Scripts

| Script                                                 | Purpose                                                                                                                                   |
| ------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `npm run typecheck` / `lint` / `format`                | tsc, ESLint, Prettier                                                                                                                     |
| `npm test`                                             | Vitest (jsdom), mocks plus the HTTP client against a stubbed `fetch`                                                                      |
| `npm run build`                                        | the shipped HTTP build → `dist/`                                                                                                          |
| `npm run build:mock`                                   | the mock build → `dist-mock/`                                                                                                             |
| `npm run e2e`                                          | Playwright, Chromium 1024×600 touch, against the mock build (run `build:mock` first). First time: `npx playwright install chromium`       |
| `npm run e2e:http`                                     | the same specs against `dist/` served by the edge service in Mode A with the fake sync server (run `build` first; needs the repo `.venv`) |
| `npm run size`                                         | gzipped initial JS vs the 130 KB target, and checks `dist/` has no mock code, env names or secret fields                                  |
| `SCREENSHOTS=1 npm run e2e -- e2e/screenshots.spec.ts` | regenerates `screenshots/`                                                                                                                |

`e2e:http` starts `e2e/edge_server.py`: a temp data dir, a test credential, a synthetic replay manifest and the fake sync server. It adds two routes only that test app has (`/__e2e/reset`, `/__e2e/press`); they are not part of the edge service or its contract. Tests run one at a time from an empty store. Tests that need `?scenario=` failures, mock delays or the browser-stored mock registration are skipped there, each with the reason.

## Physical button

In HTTP mode the kiosk polls `GET /local/capture/button-events` while a capture screen is open (every 300 ms). The first poll only records the cursor, so a press made before the screen opened never captures. Polling is in the accepted v0.1.0 contract; SSE would need a revision.

In mock builds, the `b` key or the "Simulate button" control simulates the button.

## Demo scenarios (mock only)

Append `?scenario=` flags (comma-separated) to the URL, e.g. `http://localhost:5180/?scenario=capture-timeout,submit-fail`. Each failure fires once; retry succeeds.

`regions-loading-slow`, `register-offline`, `claim-not-found` (persistent), `capture-timeout`, `capture-qc-fail`, `submit-fail`, `save-fail`, `training-fail`. `?fresh=1` clears the stored registration.

All images are procedural or replayed synthetic pairs and marked SYNTHETIC. No Raspberry Pi performance has been measured.
