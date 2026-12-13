import type { ReactNode } from 'react'
import { cn } from '@/lib'
import { DemoBadge, useDataSource } from './DemoBadge'

/** Fixed 1024×600 kiosk frame: content area + a slim persistent demo strip. */
export function ScreenShell({ children, gradient, className }: { children: ReactNode; gradient?: boolean; className?: string }) {
  const source = useDataSource()
  return (
    <div className="flex h-full w-full flex-col overflow-hidden" style={gradient ? { background: 'var(--gradient-onboarding)' } : undefined}>
      <main className={cn('flex min-h-0 flex-1 flex-col', className)}>{children}</main>
      <div className="flex h-6 shrink-0 items-center justify-center">
        <DemoBadge source={source} />
      </div>
    </div>
  )
}
