import type { Theme } from './types'

// Client-local in every mode (no /local endpoint). Keep key and 'light' fallback rule in sync with public/theme-boot.js.
const KEY = 'gv.theme'

export function getTheme(): Theme {
  try {
    return localStorage.getItem(KEY) === 'light' ? 'light' : 'dark'
  } catch {
    return 'dark'
  }
}

export const setTheme = (t: Theme) => localStorage.setItem(KEY, t)
