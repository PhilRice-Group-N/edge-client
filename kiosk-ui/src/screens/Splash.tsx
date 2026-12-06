import { useEffect, useState } from 'react'
import { useNavigate } from '@tanstack/react-router'
import { ScreenShell } from '@/components/layout/ScreenShell'
import { Logo } from '@/components/layout/Logo'
import { useKiosk } from '@/store/kiosk'

export function Splash() {
  const navigate = useNavigate()
  const [started, setStarted] = useState(false)
  useEffect(() => {
    const raf = requestAnimationFrame(() => setStarted(true))
    const t = setTimeout(() => {
      void navigate({ to: useKiosk.getState().device ? '/home' : '/setup/region', replace: true })
    }, 1500)
    return () => {
      cancelAnimationFrame(raf)
      clearTimeout(t)
    }
  }, [navigate])
  return (
    <ScreenShell gradient className="items-center justify-center gap-4">
      <Logo size={72} onGradient />
      <p className="text-[#f3f1e7]">Rice chalkiness research screening</p>
      <div className="mt-4 h-1 w-64 overflow-hidden rounded-full bg-black/30" role="progressbar" aria-label="Loading">
        <div className="h-full rounded-full bg-[#a5d66b]" style={{ width: started ? '100%' : '0%', transition: 'width 1500ms linear' }} />
      </div>
    </ScreenShell>
  )
}
