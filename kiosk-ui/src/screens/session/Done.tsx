import { useEffect } from 'react'
import { useNavigate, useParams } from '@tanstack/react-router'
import { CheckCircle2 } from 'lucide-react'
import { ScreenShell } from '@/components/layout/ScreenShell'
import { Button } from '@/components/ui/Button'
import { useKiosk } from '@/store/kiosk'

export function Done() {
  const navigate = useNavigate()
  const { id } = useParams({ strict: false })
  const discard = useKiosk((s) => s.discardSession)
  const session = useKiosk((s) => s.session)
  const submit = useKiosk((s) => s.submit)
  const ok = !!session && session.id === id && submit.step === 'queued' && submit.status === 'idle'
  useEffect(() => {
    if (ok) return
    if (session && session.id === id) void navigate({ to: '/session/$id/capture', params: { id: session.id }, replace: true })
    else void navigate({ to: '/home', replace: true })
  }, [ok, session, id, navigate])
  if (!ok) return null
  return (
    <ScreenShell className="items-center justify-center gap-4">
      <CheckCircle2 size={72} className="text-success" />
      <h1 className="text-3xl font-bold">Saved and queued for sync</h1>
      <p className="text-fg-muted">Results appear in the dashboard after host analysis.</p>
      <Button
        onClick={() => {
          discard()
          void navigate({ to: '/home', replace: true })
        }}
      >
        Back to Home
      </Button>
    </ScreenShell>
  )
}
