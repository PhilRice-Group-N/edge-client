import { useState } from 'react'
import { useNavigate } from '@tanstack/react-router'
import { ArrowLeft } from 'lucide-react'
import { ScreenShell } from '@/components/layout/ScreenShell'
import { TopBar } from '@/components/layout/TopBar'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Field } from '@/components/ui/Field'
import { Stepper } from '@/components/ui/Stepper'
import { ERROR_TEXT, isUuid, storageLabelBase, toCode } from '@/lib'
import type { ServiceErrorCode } from '@/services/types'
import { useKiosk } from '@/store/kiosk'

export function Details() {
  const navigate = useNavigate()
  const startSession = useKiosk((s) => s.startSession)
  const [name, setName] = useState('')
  const [variety, setVariety] = useState('')
  const [sampleId, setSampleId] = useState('')
  const [starting, setStarting] = useState(false)
  const [touched, setTouched] = useState(false)
  const [error, setError] = useState<ServiceErrorCode | null>(null)
  const missing = !name.trim()
  const invalidSampleId = !!sampleId.trim() && !isUuid(sampleId)
  const start = async () => {
    setTouched(true)
    setError(null)
    if (missing || invalidSampleId) return
    setStarting(true)
    try {
      const s = await startSession({ name, variety: variety.trim() || null, sampleId: sampleId.trim() || null })
      void navigate({ to: '/session/$id/capture', params: { id: s.id } })
    } catch (e) {
      setError(toCode(e))
    } finally {
      setStarting(false)
    }
  }
  return (
    <ScreenShell>
      <TopBar
        left={
          <Button variant="ghost" onClick={() => void navigate({ to: '/session/operator' })}>
            <ArrowLeft size={20} /> Back
          </Button>
        }
        center="Step 2 of 2 · Session"
      />
      <div className="mx-auto flex min-h-0 w-[480px] flex-1 flex-col justify-center gap-3">
        <Stepper step={2} total={2} label="Session" />
        <div className="text-center">
          <h1 className="text-3xl font-bold">Session details</h1>
          <p className="text-fg-muted">Name this session. Add a sample ID to enable sync.</p>
        </div>
        <Field label="Session name *" value={name} onChange={(e) => setName(e.target.value)} error={touched && missing ? 'Session name is required' : null} />
        <Field label="Rice variety (optional)" value={variety} onChange={(e) => setVariety(e.target.value)} />
        <Field label="Sample ID (optional)" mono value={sampleId} onChange={(e) => setSampleId(e.target.value)} error={touched && invalidSampleId ? 'Enter a valid UUID' : null} />
        <p className="text-sm text-fg-muted">Stored as {storageLabelBase(variety)}_YYYYMMDD_HHmmss</p>
        {error && <Banner>{ERROR_TEXT[error]}</Banner>}
        <Button disabled={starting} onClick={() => void start()}>
          {starting ? 'Starting…' : 'Start Session'}
        </Button>
      </div>
    </ScreenShell>
  )
}
