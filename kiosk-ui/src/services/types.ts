export type Region = { id: string; name: string }
export type Mode = 'production' | 'training'
export type Device = { id: string; name: string; regionId: string; mode: Mode }
export type CapturePair = { id: string; index: number; capturedAt: string; rgbUrl: string; nirUrl: string; source: 'synthetic' }
export type Session = { id: string; operatorName: string | null; name: string; variety: string | null; storageLabel: string; pairs: CapturePair[] }
export type SubmitStep = 'saving' | 'queued'
export type EdgeConfig = { deviceId: string; apiBaseUrl: string; edgeMode: Mode; deviceSecretSet: boolean }
export type Theme = 'dark' | 'light'

export type ServiceErrorCode = 'unreachable' | 'not_found' | 'capture_timeout' | 'capture_qc_failed' | 'submit_failed' | 'save_failed' | 'invalid'

export class ServiceError extends Error {
  code: ServiceErrorCode
  constructor(code: ServiceErrorCode, message?: string) {
    super(message ?? code)
    this.name = 'ServiceError'
    this.code = code
  }
}

export interface EdgeServices {
  device: {
    getRegistration(): Promise<Device | null>
    listRegions(): Promise<Region[]>
    register(regionId: string): Promise<Device>
    claim(deviceId: string): Promise<Device>
    reset(): Promise<void>
  }
  capture: { capturePair(replacePairId?: string): Promise<CapturePair>; onButtonPress(cb: () => void): () => void }
  sessions: {
    create(input: { operatorName: string | null; name: string; variety: string | null }): Promise<Session>
    deletePair(sessionId: string, pairId: string): Promise<Session>
    discard(sessionId: string): Promise<void>
  }
  submission: { submit(sessionId: string, onStep: (s: SubmitStep) => void): Promise<{ queuedPairs: number }> }
  training: { capturePair(): Promise<CapturePair>; stats(): Promise<{ captured: number; savedForExport: number; last: string | null }> }
  settings: {
    getTheme(): Theme
    setTheme(t: Theme): void
    getConfig(): Promise<EdgeConfig>
    saveConfig(c: Partial<EdgeConfig> & { deviceSecret?: string }): Promise<void>
    localStats(): Promise<{ pairsOnDisk: number }>
  }
}
