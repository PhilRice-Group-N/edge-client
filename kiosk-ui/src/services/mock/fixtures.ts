import type { Region } from '../types'

export const DEMO_DEVICE_ID = '6d6d7340-0786-4438-afae-0c85246df650'
export const DEMO_DEVICE_NAME = 'Demo Pi (mock)'

export const REGIONS: Region[] = [
  'Ilocos Region',
  'Cagayan Valley',
  'Central Luzon',
  'CALABARZON',
  'MIMAROPA',
  'Bicol Region',
  'Western Visayas',
  'Central Visayas',
  'Eastern Visayas',
  'Zamboanga Peninsula',
  'Northern Mindanao',
  'Davao Region',
  'SOCCSKSARGEN',
  'Caraga',
  'CAR',
  'BARMM',
  'NCR',
].map((name, i) => ({ id: `region-${i + 1}`, name }))

export const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
export const isUuid = (s: string) => UUID_RE.test(s.trim())

export const delay = (ms: number) => new Promise<void>((r) => setTimeout(r, ms))

/** Delays in ms (mutable so unit tests can zero them). */
export const DELAYS = { regions: 600, register: 1000, capture: 1500, submitStep: 800 }
