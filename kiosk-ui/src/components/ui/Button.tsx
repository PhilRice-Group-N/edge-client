import type { ButtonHTMLAttributes } from 'react'
import { cn } from '@/lib'

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger'

const styles: Record<Variant, string> = {
  primary: 'bg-primary text-primary-fg hover:bg-primary-hover border-transparent',
  secondary: 'bg-surface-2 text-fg hover:bg-border border-border',
  ghost: 'bg-transparent text-fg hover:bg-surface-2 border-transparent',
  danger: 'bg-transparent text-danger hover:bg-surface-2 border-danger',
}

export function Button({ variant = 'primary', className, type = 'button', ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      type={type}
      className={cn(
        'inline-flex min-h-[56px] min-w-[56px] items-center justify-center gap-2 rounded-md border px-6 text-base font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50',
        styles[variant],
        className,
      )}
      {...props}
    />
  )
}

export function IconButton({ label, className, children, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button
      type="button"
      aria-label={label}
      className={cn('inline-flex h-[56px] w-[56px] items-center justify-center rounded-md border border-transparent text-fg transition-colors hover:bg-surface-2', className)}
      {...props}
    >
      {children}
    </button>
  )
}
