import type { HTMLAttributes } from 'react'
import { cn } from '@/lib'

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('rounded-lg border border-border bg-surface p-4 shadow-[var(--shadow-1)]', className)} {...props} />
}
