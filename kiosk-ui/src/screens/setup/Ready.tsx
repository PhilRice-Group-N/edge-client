import { useNavigate } from '@tanstack/react-router'
import { SetupFrame } from './SetupFrame'
import { Button } from '@/components/ui/Button'
import { useKiosk } from '@/store/kiosk'

export function Ready() {
  const navigate = useNavigate()
  const device = useKiosk((s) => s.device)
  return (
    <SetupFrame title="Device Ready" subtitle={device?.name}>
      <div className="mx-auto flex h-[140px] w-[140px] flex-col items-center justify-center rounded-md border-2 border-dashed border-border text-fg-muted">
        <span className="font-semibold">QR</span>
        <span className="text-sm">QR placeholder</span>
      </div>
      <p className="text-center text-sm text-fg-muted">Scan to view in dashboard</p>
      <div className="text-center">
        <p className="text-xs font-semibold tracking-widest text-fg-muted">DEVICE ID</p>
        <p className="font-mono text-sm break-all">{device?.id}</p>
      </div>
      <Button onClick={() => void navigate({ to: '/home', replace: true })}>Start Using →</Button>
    </SetupFrame>
  )
}
