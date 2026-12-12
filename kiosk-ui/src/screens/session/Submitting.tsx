import { useEffect, useRef } from 'react'
import { useNavigate, useParams } from '@tanstack/react-router'
import { Check } from 'lucide-react'
import { ScreenShell } from '@/components/layout/ScreenShell'
import { Button } from '@/components/ui/Button'
import { Banner } from '@/components/ui/Banner'
import { Spinner } from '@/components/ui/Spinner'
import { useShallow } from 'zustand/react/shallow'
import { useKiosk } from '@/store/kiosk'
import { ERROR_TEXT, cn } from '@/lib'

export function Submitting() {
  const navigate = useNavigate()
  const { id } = useParams({ strict: false })
  const { session, submit, submitSession } = useKiosk(useShallow((s) => ({ session: s.session, submit: s.submit, submitSession: s.submitSession })))
  const started = useRef(false)
  const ok = !!session && session.id === id

  const run = async () => {
    if (await submitSession()) void navigate({ to: '/session/$id/done', params: { id: useKiosk.getState().session?.id ?? '' }, replace: true })
  }
  useEffect(() => {
    if (!ok) return void navigate({ to: '/home', replace: true })
    const { session: cur, capture } = useKiosk.getState()
    if (!cur || cur.id !== id) return void navigate({ to: '/home', replace: true })
    if (cur.pairs.length === 0 || capture.status === 'busy') {
      return void navigate({ to: '/session/$id/capture', params: { id: cur.id }, replace: true })
    }
    if (started.current) return
    started.current = true
    void run()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ok, id])
  if (!ok || !session) return null

  const failed = submit.status === 'error'
  const steps = [
    { id: 'saving', label: 'Saving' },
    { id: 'queued', label: 'Queued' },
  ]
  const idx = submit.step === 'queued' ? 1 : 0
  return (
    <ScreenShell className="items-center justify-center gap-5">
      <h1 className="text-3xl font-bold">Submitting for Analysis</h1>
      <p className="text-fg-muted">Queuing {session.pairs.length} pairs…</p>
      <ol className="flex items-center gap-4">
        {steps.map((s, i) => (
          <li key={s.id} className={cn('flex items-center gap-2 rounded-full border px-4 py-2', i <= idx && !failed ? 'border-accent text-accent' : 'border-border text-fg-muted')}>
            {i < idx ? <Check size={18} /> : i === idx && !failed ? <Spinner size={18} /> : null}
            {s.label}
          </li>
        ))}
      </ol>
      {failed && submit.error ? (
        <>
          <Banner className="w-[520px]">{ERROR_TEXT[submit.error]}</Banner>
          <div className="flex gap-3">
            <Button onClick={() => void run()}>Retry</Button>
            <Button variant="secondary" onClick={() => void navigate({ to: '/session/$id/capture', params: { id: session.id } })}>
              Back to session
            </Button>
          </div>
        </>
      ) : (
        <p className="text-sm text-fg-muted">Keep the device on until this finishes.</p>
      )}
    </ScreenShell>
  )
}
