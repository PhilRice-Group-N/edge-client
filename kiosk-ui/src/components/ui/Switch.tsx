export function Switch({ checked, onCheckedChange, label }: { checked: boolean; onCheckedChange: (v: boolean) => void; label: string }) {
  const state = checked ? 'checked' : 'unchecked'
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      data-state={state}
      onClick={() => onCheckedChange(!checked)}
      className="relative h-[56px] w-[104px] shrink-0 rounded-full border border-border bg-surface-2 transition-colors data-[state=checked]:bg-primary"
    >
      <span
        data-state={state}
        className="block h-[44px] w-[44px] translate-x-[6px] rounded-full bg-fg transition-transform data-[state=checked]:translate-x-[54px]"
      />
    </button>
  )
}
