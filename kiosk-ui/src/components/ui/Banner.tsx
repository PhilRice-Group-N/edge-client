import type { ReactNode } from 'react'
import { AlertTriangle, CheckCircle2, Info } from 'lucide-react'
import { cn } from '@/lib'

const variants = {
  error: { cls: 'border-danger text-danger', Icon: AlertTriangle },
  success: { cls: 'border-success text-success', Icon: CheckCircle2 },
  info: { cls: 'border-border text-fg', Icon: Info },
}

export function Banner({ variant = 'error', children, action, className }: { variant?: keyof typeof variants; children: ReactNode; action?: ReactNode; className?: string }) {
  const { cls, Icon } = variants[variant]
  return (
    <div role={variant === 'error' ? 'alert' : 'status'} className={cn('flex items-center gap-3 rounded-md border bg-surface px-4 py-3 text-base', cls, className)}>
      <Icon size={22} className="shrink-0" />
      <div className="flex-1">{children}</div>
      {action}
    </div>
  )
}
