import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Stepper } from '@/components/ui/Stepper'
import { Banner } from '@/components/ui/Banner'
import { Switch } from '@/components/ui/Switch'
import { Details } from './session/Details'
import { Claim } from './setup/Claim'

vi.mock('@tanstack/react-router', () => ({ useNavigate: () => vi.fn() }))

beforeEach(() => localStorage.clear())

describe('components', () => {
  it('Stepper shows the step label', () => {
    render(<Stepper step={1} total={2} label="Operator" />)
    expect(screen.getByText('Step 1 of 2')).toBeInTheDocument()
    expect(screen.getByLabelText('Step 1 of 2 · Operator')).toBeInTheDocument()
  })
  it('Banner renders an alert with its action', () => {
    render(<Banner action={<button>Try again</button>}>Capture timed out.</Banner>)
    expect(screen.getByRole('alert')).toHaveTextContent('Capture timed out.')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })
  it('Session name is required before a session starts', async () => {
    render(<Details />)
    await userEvent.click(screen.getByRole('button', { name: 'Start Session' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Session name is required')
    expect(screen.queryByText('Starting…')).not.toBeInTheDocument()
  })
  it('blocks an invalid sample ID', async () => {
    render(<Details />)
    await userEvent.type(screen.getByLabelText('Session name *'), 'Batch A')
    await userEvent.type(screen.getByLabelText('Sample ID (optional)'), 'invalid')
    await userEvent.click(screen.getByRole('button', { name: 'Start Session' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a valid UUID')
    expect(screen.queryByText('Starting…')).not.toBeInTheDocument()
  })
  it('Claim only enables for a valid UUID', async () => {
    render(<Claim />)
    const btn = screen.getByRole('button', { name: 'Claim Device' })
    expect(btn).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Device ID'), 'not-a-uuid')
    expect(btn).toBeDisabled()
    await userEvent.clear(screen.getByLabelText('Device ID'))
    await userEvent.type(screen.getByLabelText('Device ID'), '3f2504e0-4f89-11d3-9a0c-0305e82c3301')
    expect(btn).toBeEnabled()
  })
  it('Switch toggles aria-checked and calls onCheckedChange', async () => {
    const onCheckedChange = vi.fn()
    function Harness() {
      const [checked, setChecked] = useState(true)
      return (
        <Switch
          label="Dark mode"
          checked={checked}
          onCheckedChange={(v) => {
            onCheckedChange(v)
            setChecked(v)
          }}
        />
      )
    }
    render(<Harness />)
    const sw = screen.getByRole('switch', { name: 'Dark mode' })
    expect(sw).toHaveAttribute('aria-checked', 'true')
    await userEvent.click(sw)
    expect(onCheckedChange).toHaveBeenCalledWith(false)
    expect(sw).toHaveAttribute('aria-checked', 'false')
    await userEvent.click(sw)
    expect(onCheckedChange).toHaveBeenCalledWith(true)
    expect(sw).toHaveAttribute('aria-checked', 'true')
  })
})
