import { useState } from 'react'
import { Dialog, DialogContent, ConfirmDialog } from '@/components/ui/Dialog'
import { Button } from '@/components/ui/Button'
import { cn, formatTime } from '@/lib'
import type { CapturePair } from '@/services/types'

type View = 'rgb' | 'nir' | 'both'
const TABS: { id: View; label: string }[] = [
  { id: 'rgb', label: 'RGB' },
  { id: 'nir', label: 'NIR 850 nm' },
  { id: 'both', label: 'Side by side' },
]

export function PreviewDialog({ pair, onClose, onDelete }: { pair: CapturePair | null; onClose: () => void; onDelete: (id: string) => void }) {
  const [view, setView] = useState<View>('rgb')
  const [confirm, setConfirm] = useState(false)
  if (!pair) return null
  const img = (src: string, alt: string) => <img src={src} alt={alt} className="min-h-0 min-w-0 flex-1 rounded-md object-contain" />
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={`Sample ${pair.index}`} full>
        <div role="tablist" className="flex gap-2">
          {TABS.map((t) => (
            <button
              key={t.id}
              role="tab"
              type="button"
              aria-selected={view === t.id}
              onClick={() => setView(t.id)}
              className={cn(
                'min-h-[56px] rounded-md border px-5 font-medium transition-colors',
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
          Sample {pair.index} · {formatTime(pair.capturedAt)} · Synthetic
        </p>
        <div className="flex justify-between">
          <Button variant="danger" onClick={() => setConfirm(true)}>
            Delete sample
          </Button>
          <Button variant="secondary" onClick={onClose}>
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
            onDelete(pair.id)
            onClose()
          }}
        />
      </DialogContent>
    </Dialog>
  )
}
