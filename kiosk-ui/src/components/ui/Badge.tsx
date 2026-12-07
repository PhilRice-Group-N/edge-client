import type { HTMLAttributes } from 'react'
import { cn } from '@/lib'

const variants = {
  neutral: 'border-border bg-surface-2 text-fg',
  accent: 'border-accent bg-accent-subtle text-accent-subtle-fg',
  warning: 'border-warning bg-warning-subtle text-warning',
}

export function Badge({ variant = 'neutral', className, ...props }: HTMLAttributes<HTMLSpanElement> & { variant?: keyof typeof variants }) {
  return <span className={cn('inline-flex items-center rounded-full border px-3 py-1 text-sm font-medium tabular-nums', variants[variant], className)} {...props} />
}
