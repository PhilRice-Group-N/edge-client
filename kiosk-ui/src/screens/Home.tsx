import { useNavigate } from '@tanstack/react-router'
import { Camera, FlaskConical, Settings } from 'lucide-react'
import { ScreenShell } from '@/components/layout/ScreenShell'
import { TopBar } from '@/components/layout/TopBar'
import { Logo } from '@/components/layout/Logo'
import { Badge } from '@/components/ui/Badge'
import { IconButton } from '@/components/ui/Button'
import { useKiosk } from '@/store/kiosk'

function ModeCard({ icon, title, text, onClick }: { icon: React.ReactNode; title: string; text: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex min-h-[200px] flex-1 flex-col items-start justify-center gap-3 rounded-lg border border-border bg-surface p-6 text-left transition-colors hover:border-accent hover:bg-surface-2"
    >
      <span className="text-accent">{icon}</span>
      <span className="text-2xl font-bold">{title}</span>
      <span className="text-fg-muted">{text}</span>
    </button>
  )
}

export function Home() {
  const navigate = useNavigate()
  const device = useKiosk((s) => s.device)
  return (
    <ScreenShell>
      <TopBar
        left={<Logo size={36} />}
        right={
          <>
            <Badge variant="accent">{device?.name}</Badge>
            <IconButton label="Settings" onClick={() => void navigate({ to: '/settings' })}>
              <Settings size={24} />
            </IconButton>
          </>
        }
      />
      <div className="flex min-h-0 flex-1 flex-col justify-center gap-6 p-8">
        <div>
          <h1 className="text-3xl font-bold">Select Mode</h1>
          <p className="text-fg-muted">Choose how to use this device</p>
        </div>
        <div className="flex gap-6">
          <ModeCard
            icon={<Camera size={36} />}
            title="Chalkiness Analysis"
            text="Capture paired RGB-NIR samples and queue them for analysis"
            onClick={() => void navigate({ to: '/session/operator' })}
          />
          <ModeCard
            icon={<FlaskConical size={36} />}
            title="Training Data Capture"
            text="Capture paired images for the training dataset"
            onClick={() => void navigate({ to: '/training' })}
          />
        </div>
      </div>
    </ScreenShell>
  )
}
