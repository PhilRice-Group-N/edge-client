import { Select as S } from 'radix-ui'
import { Check, ChevronDown } from 'lucide-react'
import { cn } from '@/lib'

export type Option = { value: string; label: string }

export function Select({
  value,
  onValueChange,
  options,
  placeholder,
  label,
  className,
}: {
  value: string
  onValueChange: (v: string) => void
  options: Option[]
  placeholder?: string
  label: string
  className?: string
}) {
  return (
    <S.Root value={value || undefined} onValueChange={onValueChange}>
      <S.Trigger
        aria-label={label}
        className={cn(
          'flex h-[56px] w-full items-center justify-between rounded-md border border-border-strong bg-surface px-4 text-left text-base text-fg data-[placeholder]:text-fg-muted',
          className,
        )}
      >
        <S.Value placeholder={placeholder} />
        <S.Icon>
          <ChevronDown size={20} />
        </S.Icon>
      </S.Trigger>
      <S.Portal>
        <S.Content
          position="popper"
          sideOffset={4}
          className="z-50 max-h-[260px] w-[var(--radix-select-trigger-width)] overflow-hidden rounded-md border border-border bg-surface text-fg shadow-[var(--shadow-2)]"
        >
          <S.Viewport className="max-h-[260px] overflow-y-auto p-1">
            {options.map((o) => (
              <S.Item
                key={o.value}
                value={o.value}
                className="flex min-h-[56px] cursor-pointer items-center justify-between rounded-sm px-3 text-base outline-none data-[highlighted]:bg-accent-subtle"
              >
                <S.ItemText>{o.label}</S.ItemText>
                <S.ItemIndicator>
                  <Check size={18} />
                </S.ItemIndicator>
              </S.Item>
            ))}
          </S.Viewport>
        </S.Content>
      </S.Portal>
    </S.Root>
  )
}
