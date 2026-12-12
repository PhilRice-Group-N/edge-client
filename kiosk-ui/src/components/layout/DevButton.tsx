import { useEffect } from 'react'
import { pressButton } from '@/services/mock/capture'
import { Button } from '@/components/ui/Button'

/** Mock builds only (screens mount it behind a build-time check): the `b` key or this control simulates the physical capture button. */
export function DevButton() {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      if (e.key === 'b' && !['INPUT', 'TEXTAREA'].includes(t.tagName)) pressButton()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  return (
    <Button variant="ghost" onClick={pressButton} className="text-xs">
      Simulate button
    </Button>
  )
}
