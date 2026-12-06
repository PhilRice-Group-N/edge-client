import { useNavigate } from '@tanstack/react-router'
import { CheckCircle2 } from 'lucide-react'
import { ScreenShell } from '@/components/layout/ScreenShell'
import { Button } from '@/components/ui/Button'
import { useKiosk } from '@/store/kiosk'

export function Done() {
  const navigate = useNavigate()
  const discard = useKiosk((s) => s.discardSession)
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
