import type { ReactNode } from 'react'
import { cn } from '@/lib'

export function TopBar({ left, center, right, className }: { left?: ReactNode; center?: ReactNode; right?: ReactNode; className?: string }) {
  return (
    <header className={cn('flex h-[72px] shrink-0 items-center justify-between gap-4 border-b border-border px-4', className)}>
      <div className="flex min-w-[160px] items-center gap-3">{left}</div>
      <div className="flex flex-1 items-center justify-center gap-3 text-lg font-semibold">{center}</div>
      <div className="flex min-w-[160px] items-center justify-end gap-3">{right}</div>
    </header>
  )
}
