import { useEffect, useState } from 'react'
import { useNavigate, useParams } from '@tanstack/react-router'
import { ArrowLeft, Maximize2 } from 'lucide-react'
import { ScreenShell } from '@/components/layout/ScreenShell'
import { TopBar } from '@/components/layout/TopBar'
import { DevButton } from '@/components/layout/DevButton'
import { Button, IconButton } from '@/components/ui/Button'
import { Badge } from '@/components/ui/Badge'
import { Banner } from '@/components/ui/Banner'
import { Card } from '@/components/ui/Card'
import { ConfirmDialog } from '@/components/ui/Dialog'
import { Spinner } from '@/components/ui/Spinner'
import { PreviewDialog } from './PreviewDialog'
import { useShallow } from 'zustand/react/shallow'
import { useKiosk } from '@/store/kiosk'
import { ERROR_TEXT, formatTime } from '@/lib'

export function Capture() {
  const navigate = useNavigate()
  const { id } = useParams({ strict: false })
  const { session, capture, submit, capturePair, recapturePair, deletePair, abandonSession, dismissCaptureError, onButtonPress } = useKiosk(
    useShallow((s) => ({
      session: s.session,
      capture: s.capture,
      submit: s.submit,
      capturePair: s.capturePair,
      recapturePair: s.recapturePair,
      deletePair: s.deletePair,
      abandonSession: s.abandonSession,
      dismissCaptureError: s.dismissCaptureError,
      onButtonPress: s.onButtonPress,
    })),
  )
  const [previewId, setPreviewId] = useState<string | null>(null)
  const [recapturing, setRecapturing] = useState(false)
  const [confirmBack, setConfirmBack] = useState(false)
  const ok = !!session && session.id === id

  useEffect(() => {
    if (!ok) return
    return onButtonPress(() => void useKiosk.getState().capturePair())
  }, [ok, onButtonPress])
  useEffect(() => {
    if (!ok) void navigate({ to: '/home', replace: true })
  }, [ok, navigate])
  if (!ok || !session) return null

  const busy = capture.status === 'busy'
  const n = session.pairs.length
  const preview = session.pairs.find((p) => p.id === previewId) ?? null
  const back = () => (n > 0 ? setConfirmBack(true) : void navigate({ to: '/session/details' }))

  return (
    <ScreenShell>
      <TopBar
        left={
          <Button variant="ghost" disabled={busy} onClick={back}>
            <ArrowLeft size={20} /> Back
          </Button>
        }
        center={session.name}
        right={<Badge variant="accent">{n} pairs captured</Badge>}
      />
      <div className="grid min-h-0 flex-1 grid-cols-2 gap-4 p-4">
        <Card data-testid="preview-panel" className="flex flex-col items-center justify-center gap-2 text-center text-fg-muted">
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
        <Card data-scroll className="flex min-h-0 flex-col gap-3 overflow-y-auto">
          <p className="text-xs font-semibold tracking-widest text-fg-muted">PAIRED SAMPLES</p>
          {n === 0 ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-1 text-center text-fg-muted">
              <p className="font-semibold text-fg">No samples yet</p>
              <p>Press Capture to start</p>
              <p className="text-sm">You can also press the physical button on the device</p>
            </div>
          ) : (
            [...session.pairs].reverse().map((p) => (
              <div key={p.id} data-testid="pair-card" className="flex items-center gap-3 rounded-md border border-border bg-surface-2 p-2">
                <div className="flex-1">
                  <p className="font-semibold">Sample {p.index}</p>
                  <p className="text-sm text-fg-muted">{formatTime(p.capturedAt)}</p>
                </div>
                <figure className="text-center text-xs whitespace-nowrap text-fg-muted">
                  <img src={p.nirUrl} alt={`Sample ${p.index} NIR 850 nm`} className="h-12 w-[72px] rounded-sm object-cover" />
                  NIR 850 nm
                </figure>
                <figure className="text-center text-xs whitespace-nowrap text-fg-muted">
                  <img src={p.rgbUrl} alt={`Sample ${p.index} RGB`} className="h-12 w-[72px] rounded-sm object-cover" />
                  RGB
                </figure>
                <IconButton
                  label={`Open sample ${p.index}`}
                  onClick={() => {
                    dismissCaptureError()
                    setPreviewId(p.id)
                  }}
                >
                  <Maximize2 size={20} />
                </IconButton>
              </div>
            ))
          )}
        </Card>
      </div>
      <div className="flex shrink-0 flex-col gap-2 px-4 pb-2">
        {!preview && capture.status === 'error' && capture.error && (
          <Banner
            action={
              <Button
                variant="secondary"
                onClick={() => {
                  dismissCaptureError()
                  void capturePair()
                }}
              >
                Try again
              </Button>
            }
          >
            {ERROR_TEXT[capture.error]}
          </Banner>
        )}
        <div className="flex items-center gap-3">
          <Button disabled={busy} onClick={() => void capturePair()} className="flex-1">
            {busy ? 'Capturing…' : 'Capture Pair'}
          </Button>
          <Button
            variant="secondary"
            disabled={n === 0 || busy || submit.status === 'busy'}
            onClick={() => void navigate({ to: '/session/$id/submit', params: { id: session.id } })}
            className="flex-1"
          >
            Submit for Analysis →
          </Button>
          {import.meta.env.VITE_EDGE_SERVICES === 'mock' && <DevButton />}
        </div>
      </div>
      <PreviewDialog
        pair={preview}
        busy={busy}
        recapturing={recapturing}
        error={capture.status === 'error' ? capture.error : null}
        onClose={() => {
          dismissCaptureError()
          setPreviewId(null)
        }}
        onDelete={deletePair}
        onRecapture={(id) => {
          setRecapturing(true)
          void recapturePair(id)
            .then((nextId) => {
              if (nextId) setPreviewId(nextId)
            })
            .finally(() => setRecapturing(false))
        }}
      />
      <ConfirmDialog
        open={confirmBack}
        onOpenChange={setConfirmBack}
        title="Discard this session?"
        description="The captured pairs in this session will be lost."
        confirmLabel="Discard"
        onConfirm={() => {
          setConfirmBack(false)
          void abandonSession().then(() => navigate({ to: '/home' }))
        }}
      />
    </ScreenShell>
  )
}
