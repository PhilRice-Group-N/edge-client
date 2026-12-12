import { useEffect } from 'react'
import { useNavigate } from '@tanstack/react-router'
import { ScreenShell } from '@/components/layout/ScreenShell'
import { TopBar } from '@/components/layout/TopBar'
import { DevButton } from '@/components/layout/DevButton'
import { Button } from '@/components/ui/Button'
import { Badge } from '@/components/ui/Badge'
import { Banner } from '@/components/ui/Banner'
import { Card } from '@/components/ui/Card'
import { Spinner } from '@/components/ui/Spinner'
import { StatCard } from '@/components/ui/StatCard'
import { useShallow } from 'zustand/react/shallow'
import { useKiosk } from '@/store/kiosk'
import { ERROR_TEXT, formatTime } from '@/lib'

export function Training() {
  const navigate = useNavigate()
  const { training, trainingCapture, loadTrainingStats, dismissTrainingError, onButtonPress } = useKiosk(
    useShallow((s) => ({
      training: s.training,
      trainingCapture: s.trainingCapture,
      loadTrainingStats: s.loadTrainingStats,
      dismissTrainingError: s.dismissTrainingError,
      onButtonPress: s.onButtonPress,
    })),
  )
  useEffect(() => {
    void loadTrainingStats()
    return onButtonPress(() => void useKiosk.getState().trainingCapture())
  }, [loadTrainingStats, onButtonPress])
  const busy = training.status === 'busy'
  return (
    <ScreenShell>
      <TopBar center="Training Data Capture" right={<Badge variant="warning">Training</Badge>} />
      <div className="grid min-h-0 flex-1 grid-cols-2 gap-4 p-4">
        <Card className="flex flex-col items-center justify-center gap-2 text-center text-fg-muted">
          {busy ? (
            <>
              <Spinner size={32} />
              <p className="text-lg font-semibold text-fg">Capturing…</p>
              <p>Switching NIR and white light, hold still</p>
            </>
          ) : (
            <p className="text-lg">Preview unavailable</p>
          )}
        </Card>
        <div className="flex min-h-0 flex-col gap-3">
          <Card className="text-sm">Capture button active: press the physical button or Capture to save a paired sample for dataset export</Card>
          <div className="flex gap-3">
            <StatCard label="Captured" value={training.stats.captured} />
            <StatCard label="Saved for export" value={training.stats.savedForExport} />
          </div>
          <p className="text-sm text-fg-muted">Last capture: {formatTime(training.stats.last)}</p>
        </div>
      </div>
      <div className="flex shrink-0 flex-col gap-2 px-4 pb-2">
        {training.status === 'error' && training.error && (
          <Banner
            action={
              <Button
                variant="secondary"
                onClick={() => {
                  dismissTrainingError()
                  void trainingCapture()
                }}
              >
                Try again
              </Button>
            }
          >
            {ERROR_TEXT[training.error]}
          </Banner>
        )}
        <div className="flex items-center gap-3">
          <Button disabled={busy} onClick={() => void trainingCapture()} className="flex-1">
            {busy ? 'Capturing…' : 'Capture Pair'}
          </Button>
          <Button variant="secondary" disabled={busy} onClick={() => void navigate({ to: '/home' })} className="flex-1">
            Done
          </Button>
          {import.meta.env.VITE_EDGE_SERVICES === 'mock' && <DevButton />}
        </div>
      </div>
    </ScreenShell>
  )
}
