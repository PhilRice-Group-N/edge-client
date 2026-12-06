import { Loader2 } from 'lucide-react'

/** Static icon: the kiosk uses CSS transitions only, no keyframe animation. */
export function Spinner({ size = 20 }: { size?: number }) {
  return <Loader2 aria-hidden size={size} className="shrink-0" />
}
