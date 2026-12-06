export type ScenarioFlag =
  | 'regions-loading-slow'
  | 'regions-offline'
  | 'register-offline'
  | 'claim-not-found'
  | 'session-start-fail'
  | 'capture-timeout'
  | 'capture-qc-fail'
  | 'delete-fail'
  | 'submit-fail'
  | 'save-fail'
  | 'training-fail'

export const SCENARIO_FLAGS: ScenarioFlag[] = [
  'regions-loading-slow',
  'regions-offline',
  'register-offline',
  'claim-not-found',
  'session-start-fail',
  'capture-timeout',
  'capture-qc-fail',
  'delete-fail',
  'submit-fail',
  'save-fail',
  'training-fail',
]

export type Scenario = { flags: Set<ScenarioFlag>; fresh: boolean }

/** Parses `?scenario=a,b&fresh=1` from a query string (or the hash query). */
export function parseScenario(search: string): Scenario {
  const params = new URLSearchParams(search.startsWith('?') ? search : `?${search}`)
  const raw = (params.get('scenario') ?? '').split(',').map((s) => s.trim())
  const flags = new Set<ScenarioFlag>(raw.filter((s): s is ScenarioFlag => (SCENARIO_FLAGS as string[]).includes(s)))
  return { flags, fresh: params.get('fresh') === '1' }
}

export function readScenario(): Scenario {
  return parseScenario(typeof window === 'undefined' ? '' : window.location.search)
}

/** A one-shot failure: returns true the first time it is asked for, then false. */
export function oneShot(sc: Scenario, flag: ScenarioFlag): () => boolean {
  let used = false
  return () => {
    if (!sc.flags.has(flag) || used) return false
    used = true
    return true
  }
}
