import type { ReactNode } from 'react'
import { Dialog as D } from 'radix-ui'
import { cn } from '@/lib'
import { Button } from './Button'

export const Dialog = D.Root

export function DialogContent({ title, right, children, full, className }: { title: string; right?: ReactNode; children: ReactNode; full?: boolean; className?: string }) {
  return (
    <D.Portal>
      <D.Overlay className="fixed inset-0 z-40 bg-[var(--overlay)]" />
      <D.Content
        aria-describedby={undefined}
        className={cn(
          'fixed z-50 flex flex-col gap-4 border border-border bg-bg p-6 text-fg shadow-[var(--shadow-2)]',
          full ? 'inset-0' : 'top-1/2 left-1/2 w-[480px] -translate-x-1/2 -translate-y-1/2 rounded-lg bg-surface',
          className,
        )}
      >
        {right ? (
          <div className="flex items-center justify-between gap-4">
            <D.Title className="text-xl font-semibold">{title}</D.Title>
            {right}
          </div>
        ) : (
          <D.Title className="text-xl font-semibold">{title}</D.Title>
        )}
        {children}
      </D.Content>
    </D.Portal>
  )
}

export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel,
  cancelLabel = 'Cancel',
  onConfirm,
}: {
  open: boolean
  onOpenChange: (o: boolean) => void
  title: string
  description: string
  confirmLabel: string
  cancelLabel?: string
  onConfirm: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={title}>
        <p className="text-fg-muted">{description}</p>
        <div className="flex justify-end gap-3">
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            {cancelLabel}
          </Button>
          <Button variant="danger" onClick={onConfirm}>
            {confirmLabel}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
