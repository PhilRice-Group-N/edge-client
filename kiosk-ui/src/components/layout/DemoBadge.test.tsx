import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { DemoBadge } from './DemoBadge'

describe('DemoBadge', () => {
  it('labels genuine captures as genuine, never synthetic', () => {
    render(<DemoBadge source="genuine" />)
    expect(screen.getByText(/Genuine capture/)).toBeTruthy()
    expect(screen.queryByText(/synthetic/)).toBeNull()
  })
  it.each(['fixture', 'synthetic', undefined] as const)('keeps %s labelled synthetic', (source) => {
    render(<DemoBadge source={source} />)
    expect(screen.getByText('Demo · synthetic data')).toBeTruthy()
  })
})
