import { create } from 'zustand'
import { services } from '@/services'
import { toCode } from '@/lib'
import type { CapturePair, Device, EdgeConfig, ServiceErrorCode, Region, Session, SubmitStep, SyncStatus, Theme } from '@/services/types'

type Status = 'idle' | 'busy' | 'error'
type TrainingStats = { captured: number; savedForExport: number; last: string | null }

export type KioskState = {
  booted: boolean
  theme: Theme
  device: Device | null

  regions: Region[]
  regionsStatus: 'idle' | 'loading' | 'ready' | 'error'
  regionsError: ServiceErrorCode | null
  setup: { status: Status; error: ServiceErrorCode | null }

  operatorName: string | null
  session: Session | null
  capture: { status: Status; error: ServiceErrorCode | null }
  submit: { status: Status; step: SubmitStep | null; error: ServiceErrorCode | null; queuedPairs: number }

  training: { status: Status; error: ServiceErrorCode | null; stats: TrainingStats }

  config: EdgeConfig | null
  pairsOnDisk: number
  syncStatus: SyncStatus | null
  configSave: { status: 'idle' | 'saving' | 'saved' | 'failed' }

  boot(): Promise<void>
  setTheme(t: Theme): void
  loadRegions(): Promise<void>
  register(regionId: string): Promise<boolean>
  claim(deviceId: string): Promise<boolean>
  clearSetupError(): void
  resetDevice(): Promise<void>

  setOperator(name: string | null): void
  startSession(input: { name: string; variety: string | null; sampleId?: string | null }): Promise<Session>
  capturePair(): Promise<void>
  recapturePair(pairId: string): Promise<string | null>
  deletePair(pairId: string): Promise<boolean>
  abandonSession(): Promise<void>
  discardSession(): void
  dismissCaptureError(): void
  submitSession(): Promise<boolean>
  onButtonPress(cb: () => void): () => void

  trainingCapture(): Promise<void>
  loadTrainingStats(): Promise<void>
  dismissTrainingError(): void

  loadSettings(): Promise<void>
  saveConfig(c: Partial<Omit<EdgeConfig, 'deviceSecretSet'>>): Promise<void>
  setMode(mode: Device['mode']): void
}

const noError = { status: 'idle' as Status, error: null }

export const useKiosk = create<KioskState>((set, get) => ({
  booted: false,
  theme: 'dark',
  device: null,
  regions: [],
  regionsStatus: 'idle',
  regionsError: null,
  setup: { ...noError },
  operatorName: null,
  session: null,
  capture: { ...noError },
  submit: { status: 'idle', step: null, error: null, queuedPairs: 0 },
  training: { ...noError, stats: { captured: 0, savedForExport: 0, last: null } },
  config: null,
  pairsOnDisk: 0,
  syncStatus: null,
  configSave: { status: 'idle' },

  async boot() {
    const theme = services.settings.getTheme()
    let device: Device | null = null
    try {
      device = await services.device.getRegistration()
    } catch {
      device = null
    }
    set({ booted: true, theme, device })
  },
  setTheme(theme) {
    services.settings.setTheme(theme)
    set({ theme })
  },
  async loadRegions() {
    set({ regionsStatus: 'loading', regionsError: null })
    try {
      const regions = await services.device.listRegions()
      set({ regions, regionsStatus: 'ready', regionsError: null })
    } catch (e) {
      set({ regionsStatus: 'error', regionsError: toCode(e) })
    }
  },
  async register(regionId) {
    set({ setup: { status: 'busy', error: null } })
    try {
      const device = await services.device.register(regionId)
      set({ device, setup: { ...noError } })
      return true
    } catch (e) {
      set({ setup: { status: 'error', error: toCode(e) } })
      return false
    }
  },
  async claim(deviceId) {
    set({ setup: { status: 'busy', error: null } })
    try {
      const device = await services.device.claim(deviceId)
      set({ device, setup: { ...noError } })
      return true
    } catch (e) {
      set({ setup: { status: 'error', error: toCode(e) } })
      return false
    }
  },
  clearSetupError() {
    set({ setup: { ...noError } })
  },
  async resetDevice() {
    await services.device.reset()
    set({ device: null, session: null, operatorName: null, config: null, setup: { ...noError } })
  },

  setOperator(name) {
    set({ operatorName: name?.trim() || null })
  },
  async startSession({ name, variety, sampleId }) {
    const session = await services.sessions.create({ operatorName: get().operatorName, name, variety, sampleId: sampleId ?? null })
    set({ session, capture: { ...noError }, submit: { status: 'idle', step: null, error: null, queuedPairs: 0 } })
    return session
  },
  async capturePair() {
    const { session, capture, submit } = get()
    if (!session || capture.status === 'busy' || submit.status === 'busy' || submit.step === 'queued') return
    set({ capture: { status: 'busy', error: null } })
    try {
      const pair: CapturePair = await services.capture.capturePair(session.id)
      const { session: current, submit: curSubmit } = get()
      if (current && current.id === session.id && curSubmit.status !== 'busy' && curSubmit.step !== 'queued') {
        set({ session: { ...current, pairs: [...current.pairs, pair] } })
      }
      set({ capture: { ...noError } })
    } catch (e) {
      set({ capture: { status: 'error', error: toCode(e) } })
    }
  },
  async recapturePair(pairId) {
    const { session, capture, submit } = get()
    if (!session || capture.status === 'busy' || submit.status === 'busy' || submit.step === 'queued') return null
    set({ capture: { status: 'busy', error: null } })
    try {
      const pair: CapturePair = await services.capture.capturePair(session.id, pairId)
      const { session: current, submit: curSubmit } = get()
      if (current && current.id === session.id && curSubmit.status !== 'busy' && curSubmit.step !== 'queued') {
        set({ session: { ...current, pairs: current.pairs.map((p) => (p.id === pairId ? pair : p)) }, capture: { ...noError } })
        return pair.id
      }
      set({ capture: { ...noError } })
      return null
    } catch (e) {
      set({ capture: { status: 'error', error: toCode(e) } })
      return null
    }
  },
  async deletePair(pairId) {
    const { session, capture, submit } = get()
    if (!session || capture.status === 'busy' || submit.status === 'busy' || submit.step === 'queued') return false
    try {
      set({ session: await services.sessions.deletePair(session.id, pairId) })
      return true
    } catch {
      return false
    }
  },
  async abandonSession() {
    const { session } = get()
    if (session) await services.sessions.discard(session.id)
    get().discardSession()
  },
  discardSession() {
    set({ session: null, operatorName: null, capture: { ...noError }, submit: { status: 'idle', step: null, error: null, queuedPairs: 0 } })
  },
  dismissCaptureError() {
    if (get().capture.status === 'error') set({ capture: { ...noError } })
  },
  async submitSession() {
    const { session, capture, submit } = get()
    if (!session || session.pairs.length === 0 || capture.status === 'busy' || submit.status === 'busy' || submit.step === 'queued') return false
    set({ submit: { status: 'busy', step: 'saving', error: null, queuedPairs: 0 } })
    try {
      const { queuedPairs } = await services.submission.submit(session.id, (step) => set((s) => ({ submit: { ...s.submit, step } })))
      set({ submit: { status: 'idle', step: 'queued', error: null, queuedPairs } })
      return true
    } catch (e) {
      set({ submit: { status: 'error', step: null, error: toCode(e), queuedPairs: 0 } })
      return false
    }
  },
  onButtonPress: (cb) => services.capture.onButtonPress(cb),

  async trainingCapture() {
    if (get().training.status === 'busy') return
    set((s) => ({ training: { ...s.training, status: 'busy', error: null } }))
    try {
      await services.training.capturePair()
      set({ training: { status: 'idle', error: null, stats: await services.training.stats() } })
    } catch (e) {
      set((s) => ({ training: { ...s.training, status: 'error', error: toCode(e) } }))
    }
  },
  async loadTrainingStats() {
    const stats = await services.training.stats()
    set((s) => ({ training: { ...s.training, stats } }))
  },
  dismissTrainingError() {
    set((s) => ({ training: { ...s.training, status: 'idle', error: null } }))
  },

  async loadSettings() {
    // The queue line is informational: a status failure shows a dash, never blocks Settings.
    const [config, { pairsOnDisk }, syncStatus] = await Promise.all([services.settings.getConfig(), services.settings.localStats(), services.sync.status().catch(() => null)])
    set({ config, pairsOnDisk, syncStatus, configSave: { status: 'idle' } })
  },
  async saveConfig(c) {
    set({ configSave: { status: 'saving' } })
    try {
      await services.settings.saveConfig(c)
      set({ config: await services.settings.getConfig(), configSave: { status: 'saved' } })
    } catch {
      set({ configSave: { status: 'failed' } })
    }
  },
  setMode(mode) {
    const { device } = get()
    if (device) set({ device: { ...device, mode } })
  },
}))
