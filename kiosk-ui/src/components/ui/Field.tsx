import { useId, type InputHTMLAttributes, type ReactNode } from 'react'
import { X } from 'lucide-react'
import { cn } from '@/lib'
import { IconButton } from './Button'

type Props = InputHTMLAttributes<HTMLInputElement> & {
  label: string
  hint?: string
  error?: string | null
  mono?: boolean
  onClear?: () => void
  trailing?: ReactNode
}

export function Field({ label, hint, error, mono, onClear, trailing, className, ...props }: Props) {
  const id = useId()
  return (
    <div className={cn('flex flex-col gap-1', className)}>
      <label htmlFor={id} className="text-sm font-medium text-fg">
        {label}
      </label>
      <div className="relative flex items-center">
        <input
          id={id}
          aria-invalid={!!error}
          className={cn(
            'h-[56px] w-full rounded-md border bg-surface px-4 text-base text-fg placeholder:text-fg-muted focus:border-focus-ring disabled:cursor-not-allowed disabled:bg-disabled-bg disabled:text-disabled-fg',
            error ? 'border-danger' : 'border-border-strong',
            mono && 'font-mono',
            (onClear || trailing) && 'pr-[64px]',
          )}
          {...props}
        />
        {onClear && props.value ? (
          <IconButton label="Clear" onClick={onClear} className="absolute right-0">
            <X size={20} />
          </IconButton>
        ) : (
          trailing && <div className="absolute right-0">{trailing}</div>
        )}
      </div>
      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : hint ? (
        <p className="text-sm text-fg-muted">{hint}</p>
      ) : null}
    </div>
  )
}
