import { useEffect } from 'react'
import { pressButton } from '@/services/mock/capture'
import { Button } from '@/components/ui/Button'

/** Dev builds only: the `b` key or this control simulates the physical capture button. */
export function DevButton() {
  useEffect(() => {
    if (!import.meta.env.DEV) return
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      if (e.key === 'b' && !['INPUT', 'TEXTAREA'].includes(t.tagName)) pressButton()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  if (!import.meta.env.DEV) return null
  return (
    <Button variant="ghost" onClick={pressButton} className="text-xs">
      Simulate button
    </Button>
  )
}
