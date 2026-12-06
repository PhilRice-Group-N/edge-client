import type { ReactNode } from 'react'
import { ScreenShell } from '@/components/layout/ScreenShell'
import { Logo } from '@/components/layout/Logo'

export function SetupFrame({ title, subtitle, children, left }: { title: string; subtitle?: string; children: ReactNode; left?: ReactNode }) {
  return (
    <ScreenShell gradient>
      <div className="flex h-[72px] shrink-0 items-center px-4">
        <div className="w-[160px]">{left}</div>
        <div className="flex flex-1 justify-center">
          <Logo onGradient />
        </div>
        <div className="w-[160px]" />
      </div>
      <div className="flex min-h-0 flex-1 items-center justify-center px-4 pb-4">
        <div className="flex w-[520px] flex-col gap-4 rounded-lg border border-border bg-surface p-6 text-fg">
          <div className="text-center">
            <h1 className="text-2xl font-bold">{title}</h1>
            {subtitle && <p className="mt-1 text-fg-muted">{subtitle}</p>}
          </div>
          {children}
        </div>
      </div>
    </ScreenShell>
  )
}
