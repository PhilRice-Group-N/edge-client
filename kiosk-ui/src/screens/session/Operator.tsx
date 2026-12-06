import { useState } from 'react'
import { useNavigate } from '@tanstack/react-router'
import { Home } from 'lucide-react'
import { ScreenShell } from '@/components/layout/ScreenShell'
import { TopBar } from '@/components/layout/TopBar'
import { Button } from '@/components/ui/Button'
import { Field } from '@/components/ui/Field'
import { Stepper } from '@/components/ui/Stepper'
import { useKiosk } from '@/store/kiosk'

export function Operator() {
  const navigate = useNavigate()
  const setOperator = useKiosk((s) => s.setOperator)
  const [name, setName] = useState(useKiosk.getState().operatorName ?? '')
  const next = (n: string | null) => {
    setOperator(n)
    void navigate({ to: '/session/details' })
  }
  return (
    <ScreenShell>
      <TopBar
        left={
          <Button variant="ghost" onClick={() => void navigate({ to: '/home' })}>
            <Home size={20} /> Home
          </Button>
        }
        center="Step 1 of 2 · Operator"
      />
      <div className="mx-auto flex min-h-0 w-[480px] flex-1 flex-col justify-center gap-4">
        <Stepper step={1} total={2} label="Operator" />
        <div className="text-center">
          <h1 className="text-3xl font-bold">Who's operating?</h1>
          <p className="text-fg-muted">Enter your name to tag this session. Leave blank to skip.</p>
        </div>
        <Field label="Operator name" value={name} onChange={(e) => setName(e.target.value)} onClear={() => setName('')} />
        <Button onClick={() => next(name)}>Continue</Button>
        <Button variant="secondary" onClick={() => next(null)}>
          Skip
        </Button>
      </div>
    </ScreenShell>
  )
}
