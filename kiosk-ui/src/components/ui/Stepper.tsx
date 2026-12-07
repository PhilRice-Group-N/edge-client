import { cn } from '@/lib'

export function Stepper({ step, total, label }: { step: number; total: number; label: string }) {
  return (
    <div className="flex flex-col items-center gap-2" aria-label={`Step ${step} of ${total} · ${label}`}>
      <div className="flex gap-2">
        {Array.from({ length: total }, (_, i) => (
          <span key={i} className={cn('h-1 w-12 rounded-full transition-colors', i < step ? 'bg-accent' : 'bg-border-strong')} />
        ))}
      </div>
      <p className="text-xs font-semibold tracking-widest text-fg-muted uppercase">
        Step {step} of {total}
      </p>
    </div>
  )
}
