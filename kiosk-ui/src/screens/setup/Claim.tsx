import { useEffect, useState } from 'react'
import { useNavigate } from '@tanstack/react-router'
import { SetupFrame } from './SetupFrame'
import { Button } from '@/components/ui/Button'
import { Field } from '@/components/ui/Field'
import { useShallow } from 'zustand/react/shallow'
import { useKiosk } from '@/store/kiosk'
import { ERROR_TEXT, isUuid } from '@/lib'
import { ArrowLeft } from 'lucide-react'

export function Claim() {
  const navigate = useNavigate()
  const { setup, claim, clearSetupError } = useKiosk(useShallow((s) => ({ setup: s.setup, claim: s.claim, clearSetupError: s.clearSetupError })))
  const [id, setId] = useState('')
  useEffect(() => clearSetupError(), [clearSetupError])
  const valid = isUuid(id)
  const busy = setup.status === 'busy'
  const submit = async () => {
    if (await claim(id.trim())) void navigate({ to: '/setup/ready' })
  }
  return (
    <SetupFrame
      title="Claim Existing Device"
      subtitle="Enter the device ID shown on the original QR screen."
      left={
        <Button variant="ghost" disabled={busy} className="text-on-gradient hover:text-fg" onClick={() => void navigate({ to: '/setup/region' })}>
          <ArrowLeft size={20} /> Back
        </Button>
      }
    >
      <Field
        label="Device ID"
        mono
        disabled={busy}
        value={id}
        placeholder="00000000-0000-0000-0000-000000000000"
        hint="Format: 8-4-4-4-12 characters"
        error={setup.status === 'error' && setup.error ? ERROR_TEXT[setup.error] : null}
        onChange={(e) => {
          setId(e.target.value)
          if (setup.status === 'error') clearSetupError()
        }}
      />
      <Button disabled={!valid || busy} onClick={submit}>
        {busy ? 'Claiming…' : 'Claim Device'}
      </Button>
    </SetupFrame>
  )
}
