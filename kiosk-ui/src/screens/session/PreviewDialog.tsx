import { useEffect, useState } from 'react'
import { Dialog, DialogContent, ConfirmDialog } from '@/components/ui/Dialog'
import { DemoBadge } from '@/components/layout/DemoBadge'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { cn, ERROR_TEXT, formatTime } from '@/lib'
import type { CapturePair, ServiceErrorCode } from '@/services/types'

type View = 'rgb' | 'nir' | 'both'
const TABS: { id: View; label: string }[] = [
  { id: 'rgb', label: 'RGB' },
  { id: 'nir', label: 'NIR 850 nm' },
  { id: 'both', label: 'Side by side' },
]

export function PreviewDialog({
  pair,
  busy = false,
  recapturing = false,
  error = null,
  onClose,
  onDelete,
  onRecapture,
}: {
  pair: CapturePair | null
  busy?: boolean
  recapturing?: boolean
  error?: ServiceErrorCode | null
  onClose: () => void
  onDelete: (id: string) => Promise<boolean>
  onRecapture: (id: string) => void
}) {
  const [view, setView] = useState<View>('rgb')
  const [confirm, setConfirm] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState(false)
  useEffect(() => setDeleteError(false), [pair?.id])
  if (!pair) return null
  const handleClose = () => {
    setDeleteError(false)
    onClose()
  }
  const actionDisabled = busy || recapturing || deleting
  const shownError: ServiceErrorCode | null = error ?? (deleteError ? 'unreachable' : null)
  const img = (src: string, alt: string) => <img src={src} alt={alt} className="min-h-0 min-w-0 flex-1 rounded-md object-contain" />
  return (
    <Dialog open onOpenChange={(o) => !o && !recapturing && !deleting && handleClose()}>
      <DialogContent title={`Sample ${pair.index}`} right={<DemoBadge source={pair.source} />} full>
        <div role="tablist" className="flex gap-2">
          {TABS.map((t) => (
            <button
              key={t.id}
              role="tab"
              type="button"
              disabled={recapturing || deleting}
              aria-selected={view === t.id}
              onClick={() => setView(t.id)}
              className={cn(
                'min-h-[56px] rounded-md border px-5 font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50',
                view === t.id ? 'border-transparent bg-primary text-primary-fg' : 'border-border bg-surface-2',
              )}
            >
              {t.label}
            </button>
          ))}
        </div>
        <div className="flex min-h-0 flex-1 gap-3">
          {view !== 'nir' && img(pair.rgbUrl, 'RGB image')}
          {view !== 'rgb' && img(pair.nirUrl, 'NIR 850 nm image')}
        </div>
        <p className="text-sm text-fg-muted">
          Sample {pair.index} · {formatTime(pair.capturedAt)} · {pair.source === 'genuine' ? 'Genuine' : 'Synthetic'}
        </p>
        {shownError && <Banner>{ERROR_TEXT[shownError]}</Banner>}
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <Button variant="danger" disabled={actionDisabled} onClick={() => setConfirm(true)}>
              Delete sample
            </Button>
            <Button
              disabled={actionDisabled}
              onClick={() => {
                setDeleteError(false)
                onRecapture(pair.id)
              }}
            >
              {recapturing ? 'Capturing…' : 'Recapture'}
            </Button>
          </div>
          <Button variant="secondary" disabled={recapturing || deleting} onClick={handleClose}>
            Close
          </Button>
        </div>
        <ConfirmDialog
          open={confirm}
          onOpenChange={setConfirm}
          title="Delete this sample?"
          description="The paired sample will be removed from this session."
          confirmLabel="Delete"
          onConfirm={() => {
            setConfirm(false)
            setDeleteError(false)
            setDeleting(true)
            void onDelete(pair.id)
              .then((ok) => {
                if (ok) handleClose()
                else setDeleteError(true)
              })
              .finally(() => setDeleting(false))
          }}
        />
      </DialogContent>
    </Dialog>
  )
}
