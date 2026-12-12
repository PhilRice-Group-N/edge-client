import { useEffect, useState } from 'react'
import { useNavigate } from '@tanstack/react-router'
import { SetupFrame } from './SetupFrame'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { Banner } from '@/components/ui/Banner'
import { Spinner } from '@/components/ui/Spinner'
import { useShallow } from 'zustand/react/shallow'
import { useKiosk } from '@/store/kiosk'
import { ERROR_TEXT } from '@/lib'

export function Region() {
  const navigate = useNavigate()
  const { regions, regionsStatus, regionsError, setup, loadRegions, register, clearSetupError } = useKiosk(
    useShallow((s) => ({
      regions: s.regions,
      regionsStatus: s.regionsStatus,
      regionsError: s.regionsError,
      setup: s.setup,
      loadRegions: s.loadRegions,
      register: s.register,
      clearSetupError: s.clearSetupError,
    })),
  )
  const [regionId, setRegionId] = useState('')
  useEffect(() => {
    clearSetupError()
    if (useKiosk.getState().regionsStatus === 'idle') void loadRegions()
  }, [loadRegions, clearSetupError])

  const submit = async () => {
    if (await register(regionId)) void navigate({ to: '/setup/ready' })
  }
  const busy = setup.status === 'busy'
  return (
    <SetupFrame title="Select Your Region" subtitle="This device will be registered to the selected region.">
      {regionsStatus === 'ready' ? (
        <Select label="Region" value={regionId} onValueChange={setRegionId} placeholder="Select a region…" options={regions.map((r) => ({ value: r.id, label: r.name }))} />
      ) : regionsStatus === 'error' && regionsError ? (
        <Banner
          action={
            <Button variant="secondary" onClick={() => void loadRegions()}>
              Retry
            </Button>
          }
        >
          {ERROR_TEXT[regionsError]}
        </Banner>
      ) : (
        <p className="flex h-[56px] items-center justify-center gap-2 text-fg-muted">
          <Spinner /> Loading regions…
        </p>
      )}
      {setup.status === 'error' && setup.error && (
        <Banner
          action={
            <Button variant="secondary" onClick={submit}>
              Retry
            </Button>
          }
        >
          {ERROR_TEXT[setup.error]}
        </Banner>
      )}
      <Button disabled={regionsStatus !== 'ready' || !regionId || busy} onClick={submit}>
        {busy ? 'Registering…' : 'Register Device'}
      </Button>
      <Button variant="ghost" disabled={busy} onClick={() => void navigate({ to: '/setup/claim' })}>
        Claim an existing device →
      </Button>
    </SetupFrame>
  )
}
