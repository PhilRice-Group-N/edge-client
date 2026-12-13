export type Region = { id: string; name: string }
export type Mode = 'production' | 'training'
export type Device = { id: string; name: string; regionId: string; mode: Mode }
export type CapturePair = { id: string; index: number; capturedAt: string; rgbUrl: string; nirUrl: string; source: 'synthetic' | 'genuine' }
export type Session = { id: string; operatorName: string | null; name: string; variety: string | null; storageLabel: string; pairs: CapturePair[] }
export type SubmitStep = 'saving' | 'queued'
export type EdgeConfig = { deviceId: string; apiBaseUrl: string; edgeMode: Mode; deviceSecretSet: boolean }
export type Theme = 'dark' | 'light'
/** Capture provenance reported by /local/health (not scientific validity). */
export type DataSource = 'fixture' | 'genuine'
/** The part of `GET /local/sync/status` the kiosk shows; the wire also carries `attention` and `nextAttemptAt`. */
export type SyncStatus = {
  device: 'unregistered' | 'registered' | 'unauthorized'
  sync: 'disabled' | 'enabled'
  connection: 'unknown' | 'online' | 'offline'
  counts: { held: number; queued: number; acknowledged: number; quarantinedConflict: number; failed: number }
  lastAcknowledgedAt: string | null
  lastError: string | null
}

export type ServiceErrorCode = 'unreachable' | 'not_found' | 'capture_timeout' | 'capture_qc_failed' | 'submit_failed' | 'save_failed' | 'invalid'

/** Every ServiceErrorCode, for checking codes that arrive over the wire. `satisfies` makes the compiler reject a missing or extra code. */
export const SERVICE_ERROR_CODES: ReadonlySet<string> = new Set(
  Object.keys({
    unreachable: true,
    not_found: true,
    capture_timeout: true,
    capture_qc_failed: true,
    submit_failed: true,
    save_failed: true,
    invalid: true,
  } satisfies Record<ServiceErrorCode, true>),
)

export class ServiceError extends Error {
  code: ServiceErrorCode
  constructor(code: ServiceErrorCode, message?: string) {
    super(message ?? code)
    this.name = 'ServiceError'
    this.code = code
  }
}

export interface EdgeServices {
  health: { dataSource(): Promise<DataSource> }
  device: {
    getRegistration(): Promise<Device | null>
    listRegions(): Promise<Region[]>
    register(regionId: string): Promise<Device>
    claim(deviceId: string): Promise<Device>
    reset(): Promise<void>
  }
  capture: { capturePair(sessionId: string, replacePairId?: string): Promise<CapturePair>; onButtonPress(cb: () => void): () => void }
  sessions: {
    // sampleId (v0.4.0): the pre-registered api-server sample; without one, pairs are stored but fail to sync
    create(input: { operatorName: string | null; name: string; variety: string | null; sampleId?: string | null }): Promise<Session>
    deletePair(sessionId: string, pairId: string): Promise<Session>
    discard(sessionId: string): Promise<void>
  }
  submission: { submit(sessionId: string, onStep: (s: SubmitStep) => void): Promise<{ queuedPairs: number }> }
  training: { capturePair(): Promise<CapturePair>; stats(): Promise<{ captured: number; savedForExport: number; last: string | null }> }
  settings: {
    getTheme(): Theme
    setTheme(t: Theme): void
    getConfig(): Promise<EdgeConfig>
    saveConfig(c: Partial<Omit<EdgeConfig, 'deviceSecretSet'>>): Promise<void>
    localStats(): Promise<{ pairsOnDisk: number }>
  }
  sync: { status(): Promise<SyncStatus> }
}
