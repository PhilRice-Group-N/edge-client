import { useEffect, useState } from 'react'
import { useNavigate } from '@tanstack/react-router'
import { ArrowLeft, ChevronDown, ChevronUp } from 'lucide-react'
import { ScreenShell } from '@/components/layout/ScreenShell'
import { TopBar } from '@/components/layout/TopBar'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Field } from '@/components/ui/Field'
import { Select } from '@/components/ui/Select'
import { Switch } from '@/components/ui/Switch'
import { Banner } from '@/components/ui/Banner'
import { ConfirmDialog } from '@/components/ui/Dialog'
import { useShallow } from 'zustand/react/shallow'
import { useKiosk } from '@/store/kiosk'
import { ERROR_TEXT } from '@/lib'
import type { Mode, SyncStatus } from '@/services/types'

const Row = ({ k, v, mono }: { k: string; v: string | number; mono?: boolean }) => (
  <div className="flex items-center justify-between gap-4 py-2">
    <span className="text-fg-muted">{k}</span>
    <span className={mono ? 'font-mono text-sm' : 'font-medium'}>{v}</span>
  </div>
)

/** The real outbox queue (GET /local/sync/status): what is waiting, what the server has acknowledged. */
const queueText = (q: SyncStatus | null) => {
  if (!q) return '—'
  if (q.device === 'unauthorized') return 'Paused: enroll the device again'
  const { held, queued, acknowledged, quarantinedConflict, failed } = q.counts
  const review = quarantinedConflict + failed
  const parts = [`${queued} queued`, `${acknowledged} sent`, held ? `${held} in open sessions` : '', review ? `${review} need review` : '']
  return parts.filter(Boolean).join(' · ') + (q.sync === 'disabled' ? ' (sync off)' : '')
}

const modeLabel = (m: Mode) => (m === 'production' ? 'Production' : 'Training')

export function Settings() {
  const navigate = useNavigate()
  const { theme, setTheme, device, config, pairsOnDisk, syncStatus, configSave, loadSettings, saveConfig, setMode, resetDevice } = useKiosk(
    useShallow((s) => ({
      theme: s.theme,
      setTheme: s.setTheme,
      device: s.device,
      config: s.config,
      pairsOnDisk: s.pairsOnDisk,
      syncStatus: s.syncStatus,
      configSave: s.configSave,
      loadSettings: s.loadSettings,
      saveConfig: s.saveConfig,
      setMode: s.setMode,
      resetDevice: s.resetDevice,
    })),
  )
  const [open, setOpen] = useState(false)
  const [apiBaseUrl, setApiBaseUrl] = useState('')
  const [edgeMode, setEdgeMode] = useState<Mode>('production')
  const [confirmReset, setConfirmReset] = useState(false)

  useEffect(() => {
    void loadSettings().then(() => {
      const c = useKiosk.getState().config
      if (c) {
        setApiBaseUrl(c.apiBaseUrl)
        setEdgeMode(c.edgeMode)
      }
    })
  }, [loadSettings])

  const save = async () => {
    await saveConfig({ apiBaseUrl, edgeMode })
    if (useKiosk.getState().configSave.status === 'saved') setMode(edgeMode)
  }
  const saving = configSave.status === 'saving'

  return (
    <ScreenShell>
      <TopBar
        left={
          <Button variant="ghost" onClick={() => void navigate({ to: '/home' })}>
            <ArrowLeft size={20} /> Back
          </Button>
        }
        center="Settings"
      />
      <div className="grid min-h-0 flex-1 grid-cols-2 gap-4 p-4">
        <div className="flex min-h-0 flex-col gap-3">
          <Card>
            <p className="text-xs font-semibold tracking-widest text-fg-muted">APPEARANCE</p>
            <div className="flex items-center justify-between">
              <span>{theme === 'dark' ? 'Dark mode' : 'Light mode'}</span>
              <Switch label="Dark mode" checked={theme === 'dark'} onCheckedChange={(v) => setTheme(v ? 'dark' : 'light')} />
            </div>
          </Card>
          <Card>
            <p className="text-xs font-semibold tracking-widest text-fg-muted">DEVICE</p>
            <Row k="Name" v={device?.name ?? '—'} />
            <Row k="Device ID" v={device?.id ?? '—'} mono />
            <Row k="Mode" v={device ? modeLabel(device.mode) : '—'} />
            <Row k="Pairs on disk" v={pairsOnDisk} />
            <Row k="Sync queue" v={queueText(syncStatus)} />
          </Card>
          <Button variant="ghost" className="self-start" onClick={() => setConfirmReset(true)}>
            Reset device (demo)
          </Button>
        </div>

        <Card data-scroll className="flex min-h-0 flex-col gap-3 overflow-y-auto">
          <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex min-h-[56px] w-full items-center justify-between text-left">
            <span>
              <span className="block text-xs font-semibold tracking-widest text-fg-muted">CONFIGURATION</span>
              {!open && <span className="text-sm text-fg-muted">Device ID, credential, API URL and edge mode</span>}
            </span>
            {open ? <ChevronUp size={22} /> : <ChevronDown size={22} />}
          </button>
          {open && (
            <>
              <Field label="Device ID" mono value={config?.deviceId ?? ''} readOnly />
              <Row k="Device credential" v={config?.deviceSecretSet ? 'Enrolled' : 'Not enrolled'} />
              <p className="text-sm text-fg-muted">Credentials are enrolled at the device console, never on this screen.</p>
              <Field label="API Base URL" value={apiBaseUrl} onChange={(e) => setApiBaseUrl(e.target.value)} />
              <div className="flex flex-col gap-1">
                <span className="text-sm font-medium text-fg-muted">Edge Mode</span>
                <Select
                  label="Edge Mode"
                  value={edgeMode}
                  onValueChange={(v) => setEdgeMode(v as Mode)}
                  options={[
                    { value: 'production', label: 'Production' },
                    { value: 'training', label: 'Training' },
                  ]}
                />
              </div>
              <Button disabled={saving} onClick={save}>
                {saving ? 'Saving…' : 'Save Configuration'}
              </Button>
              {configSave.status === 'saved' && <Banner variant="success">Saved for this demo session. Settings reset when the app reloads.</Banner>}
              {configSave.status === 'failed' && <Banner>{ERROR_TEXT.save_failed}</Banner>}
              <p className="text-center text-sm text-fg-muted">Swipe ↑ for all configuration fields</p>
            </>
          )}
          <div>
            <p className="text-xs font-semibold tracking-widest text-fg-muted">ABOUT</p>
            <Row k="App" v="GrainVision Edge" />
            <Row k="Scope" v="Rice chalkiness research screening, not an official grade" />
          </div>
        </Card>
      </div>
      <ConfirmDialog
        open={confirmReset}
        onOpenChange={setConfirmReset}
        title="Reset device?"
        description="This demo action clears the registration and returns to region selection."
        confirmLabel="Reset"
        onConfirm={() => {
          setConfirmReset(false)
          void resetDevice().then(() => navigate({ to: '/setup/region', replace: true }))
        }}
      />
    </ScreenShell>
  )
}
