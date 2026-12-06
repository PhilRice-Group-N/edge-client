# GrainVision Edge: kiosk UI (Phase 1)

Electron-free, touchscreen operator UI for the edge device. Every hardware and network operation is a typed TypeScript mock with synthetic data (`src/services/mock/`). No backend, camera, GPIO, Supabase or credentials are needed. See Issue #1 for scope.

## Run locally

```bash
cd kiosk-ui
npm ci
npm run dev        # http://localhost:5180
```

Production preview (build first): `npm run build && npm run preview` → http://localhost:4180

Ports are fixed (`strictPort`). The app uses hash routing and `base: './'`.

## Scripts

| Script                                                 | Purpose                                                                                                                                    |
| ------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------ |
| `npm run typecheck` / `lint` / `format`                | tsc, ESLint, Prettier                                                                                                                      |
| `npm test`                                             | Vitest (jsdom)                                                                                                                             |
| `npm run build`                                        | `tsc --noEmit && vite build`                                                                                                               |
| `npm run e2e`                                          | Playwright, Chromium 1024×600 touch; serves `npm run preview`, so run `npm run build` first. First time: `npx playwright install chromium` |
| `npm run size`                                         | gzipped initial JS vs the 130 KB target (after build)                                                                                      |
| `SCREENSHOTS=1 npm run e2e -- e2e/screenshots.spec.ts` | regenerates `screenshots/`                                                                                                                 |

## Demo scenarios

Append `?scenario=` flags (comma-separated) to the URL, e.g. `http://localhost:5180/?scenario=capture-timeout,submit-fail`. Each failure fires once; retry succeeds.

`regions-loading-slow`, `register-offline`, `claim-not-found` (persistent), `capture-timeout`, `capture-qc-fail`, `submit-fail`, `save-fail`, `training-fail`. `?fresh=1` clears the stored registration.

In dev builds only, the `b` key or the "Simulate button" control simulates the physical capture button.

All images are procedural and marked SYNTHETIC. No Raspberry Pi performance has been measured.
