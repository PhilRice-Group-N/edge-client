import { useEffect, useState } from 'react'
import { useNavigate } from '@tanstack/react-router'
import { ArrowLeft, ChevronDown, ChevronUp, Eye, EyeOff } from 'lucide-react'
import { ScreenShell } from '@/components/layout/ScreenShell'
import { TopBar } from '@/components/layout/TopBar'
import { Button, IconButton } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Field } from '@/components/ui/Field'
import { Select } from '@/components/ui/Select'
import { Switch } from '@/components/ui/Switch'
import { Banner } from '@/components/ui/Banner'
import { ConfirmDialog } from '@/components/ui/Dialog'
import { useKiosk } from '@/store/kiosk'
import { ERROR_TEXT } from '@/lib'
import type { Mode } from '@/services/types'

const Row = ({ k, v, mono }: { k: string; v: string | number; mono?: boolean }) => (
  <div className="flex items-center justify-between gap-4 py-2">
    <span className="text-fg-muted">{k}</span>
    <span className={mono ? 'font-mono text-sm' : 'font-medium'}>{v}</span>
  </div>
)

const modeLabel = (m: Mode) => (m === 'production' ? 'Production' : 'Training')

export function Settings() {
  const navigate = useNavigate()
  const { theme, setTheme, device, config, pairsOnDisk, configSave, loadSettings, saveConfig, setMode, resetDevice } = useKiosk()
  const [open, setOpen] = useState(false)
  const [secret, setSecret] = useState('')
  const [showSecret, setShowSecret] = useState(false)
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
    await saveConfig({ apiBaseUrl, edgeMode, ...(secret ? { deviceSecret: secret } : {}) })
    if (useKiosk.getState().configSave.status === 'saved') {
      setMode(edgeMode)
      setSecret('')
    }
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
          </Card>
          <Button variant="ghost" className="self-start" onClick={() => setConfirmReset(true)}>
            Reset device (demo)
          </Button>
        </div>

        <Card data-scroll className="flex min-h-0 flex-col gap-3 overflow-y-auto">
          <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex min-h-[56px] w-full items-center justify-between text-left">
            <span>
              <span className="block text-xs font-semibold tracking-widest text-fg-muted">CONFIGURATION</span>
              {!open && <span className="text-sm text-fg-muted">Device ID, secret, API URL and edge mode</span>}
            </span>
            {open ? <ChevronUp size={22} /> : <ChevronDown size={22} />}
          </button>
          {open && (
            <>
              <Field label="Device ID" mono value={config?.deviceId ?? ''} readOnly />
              <Field
                label="Device Secret"
                type={showSecret ? 'text' : 'password'}
                value={secret}
                placeholder={config?.deviceSecretSet ? '•••••••••••• (set, write-only)' : 'Not set'}
                autoComplete="off"
                onChange={(e) => setSecret(e.target.value)}
                trailing={
                  <IconButton label={showSecret ? 'Hide secret' : 'Show secret'} onClick={() => setShowSecret(!showSecret)}>
                    {showSecret ? <EyeOff size={20} /> : <Eye size={20} />}
                  </IconButton>
                }
              />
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
