import { Switch as S } from 'radix-ui'

export function Switch({ checked, onCheckedChange, label }: { checked: boolean; onCheckedChange: (v: boolean) => void; label: string }) {
  return (
    <S.Root
      checked={checked}
      onCheckedChange={onCheckedChange}
      aria-label={label}
      className="relative h-[56px] w-[104px] shrink-0 rounded-full border border-border bg-surface-2 transition-colors data-[state=checked]:bg-primary"
    >
      <S.Thumb className="block h-[44px] w-[44px] translate-x-[6px] rounded-full bg-fg transition-transform data-[state=checked]:translate-x-[54px]" />
    </S.Root>
  )
}
