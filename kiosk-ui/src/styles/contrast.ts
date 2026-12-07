import { existsSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import rawTokensCss from './tokens.css?raw'

function loadTokensCss(): string {
  if (rawTokensCss) return rawTokensCss
  const direct = resolve(process.cwd(), 'src/styles/tokens.css')
  return readFileSync(existsSync(direct) ? direct : resolve(process.cwd(), 'kiosk-ui/src/styles/tokens.css'), 'utf8')
}

const tokensCss = loadTokensCss()

export type ThemeName = 'light' | 'dark'

export interface ContrastPair {
  fg: string
  bg: string
  minRatio: number | null
  requirement: string
  note?: 'exempt' | 'decorative'
}

export interface EvaluatedPair extends ContrastPair {
  theme: ThemeName
  fgHex: string
  bgHex: string
  ratio: number
  status: 'PASS' | 'FAIL' | 'EXEMPT' | 'DECORATIVE'
}

function parseBlock(block: string): Record<string, string> {
  const out: Record<string, string> = {}
  const re = /--([a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{3,6})\s*;/g
  for (const match of block.matchAll(re)) {
    const [, name, raw] = match
    const hex = raw.length === 4 ? `#${raw[1]}${raw[1]}${raw[2]}${raw[2]}${raw[3]}${raw[3]}` : raw
    out[name] = hex.toLowerCase()
  }
  return out
}

export function parseThemeTokens(css: string = tokensCss): Record<ThemeName, Record<string, string>> {
  const rootMatch = css.match(/^:root\s*\{([^}]*)\}/m)
  const darkMatch = css.match(/^\.dark\s*\{([^}]*)\}/m)
  if (!rootMatch || !darkMatch) {
    throw new Error('Could not locate :root and .dark blocks in tokens.css')
  }
  const light = parseBlock(rootMatch[1])
  const dark = { ...light, ...parseBlock(darkMatch[1]) }
  return { light, dark }
}

export function hexToRgb(hex: string): [number, number, number] {
  const clean = hex.replace(/^#/, '')
  if (!/^[0-9a-fA-F]{6}$/.test(clean)) {
    throw new Error(`Invalid 6-digit hex color: ${hex}`)
  }
  return [parseInt(clean.slice(0, 2), 16), parseInt(clean.slice(2, 4), 16), parseInt(clean.slice(4, 6), 16)]
}

export function relativeLuminance(hex: string): number {
  const [r, g, b] = hexToRgb(hex).map((c) => {
    const s = c / 255
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

export function contrastRatio(fgHex: string, bgHex: string): number {
  const l1 = relativeLuminance(fgHex)
  const l2 = relativeLuminance(bgHex)
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05)
}

export const PAIRS: ContrastPair[] = [
  // WCAG 1.4.3 text contrast (4.5:1)
  { fg: 'fg', bg: 'bg', minRatio: 4.5, requirement: '4.5:1 body text on bg' },
  { fg: 'fg', bg: 'surface', minRatio: 4.5, requirement: '4.5:1 text on surface' },
  { fg: 'fg', bg: 'surface-2', minRatio: 4.5, requirement: '4.5:1 text on surface-2' },
  { fg: 'fg-muted', bg: 'bg', minRatio: 4.5, requirement: '4.5:1 muted text on bg' },
  { fg: 'fg-muted', bg: 'surface', minRatio: 4.5, requirement: '4.5:1 muted text on surface' },
  { fg: 'fg-muted', bg: 'surface-2', minRatio: 4.5, requirement: '4.5:1 muted text on surface-2' },
  { fg: 'primary-fg', bg: 'primary', minRatio: 4.5, requirement: '4.5:1 text on primary' },
  { fg: 'primary-fg', bg: 'primary-hover', minRatio: 4.5, requirement: '4.5:1 text on primary-hover' },
  { fg: 'accent', bg: 'bg', minRatio: 4.5, requirement: '4.5:1 accent text on bg' },
  { fg: 'accent', bg: 'surface', minRatio: 4.5, requirement: '4.5:1 accent text on surface' },
  { fg: 'success', bg: 'surface', minRatio: 4.5, requirement: '4.5:1 success text on surface' },
  { fg: 'success', bg: 'success-subtle', minRatio: 4.5, requirement: '4.5:1 success text on success-subtle' },
  { fg: 'warning', bg: 'surface', minRatio: 4.5, requirement: '4.5:1 warning text on surface' },
  { fg: 'warning', bg: 'warning-subtle', minRatio: 4.5, requirement: '4.5:1 warning text on warning-subtle' },
  { fg: 'danger', bg: 'bg', minRatio: 4.5, requirement: '4.5:1 danger text on bg' },
  { fg: 'danger', bg: 'surface', minRatio: 4.5, requirement: '4.5:1 danger text on surface' },
  { fg: 'danger', bg: 'danger-subtle', minRatio: 4.5, requirement: '4.5:1 danger text on danger-subtle' },
  { fg: 'info', bg: 'surface', minRatio: 4.5, requirement: '4.5:1 info text on surface' },
  { fg: 'info', bg: 'info-subtle', minRatio: 4.5, requirement: '4.5:1 info text on info-subtle' },
  { fg: 'accent-subtle-fg', bg: 'accent-subtle', minRatio: 4.5, requirement: '4.5:1 accent badge text on accent-subtle' },

  // WCAG 1.4.11 non-text contrast (3:1)
  { fg: 'border-strong', bg: 'bg', minRatio: 3, requirement: '3:1 control boundary on bg' },
  { fg: 'border-strong', bg: 'surface', minRatio: 3, requirement: '3:1 control boundary on surface' },
  { fg: 'border-strong', bg: 'surface-2', minRatio: 3, requirement: '3:1 control boundary on surface-2' },
  { fg: 'focus-ring', bg: 'bg', minRatio: 3, requirement: '3:1 focus ring on bg' },
  { fg: 'focus-ring', bg: 'surface', minRatio: 3, requirement: '3:1 focus ring on surface' },
  { fg: 'accent', bg: 'bg', minRatio: 3, requirement: '3:1 accent icon on bg' },
  { fg: 'primary', bg: 'bg', minRatio: 3, requirement: '3:1 primary fill on bg' },
  { fg: 'fg-muted', bg: 'surface-2', minRatio: 3, requirement: '3:1 switch thumb (off) on surface-2' },
  { fg: 'primary-fg', bg: 'primary', minRatio: 3, requirement: '3:1 switch thumb (on) on primary' },

  // Documented exemptions (reported, not pass/fail gates)
  { fg: 'disabled-fg', bg: 'disabled-bg', minRatio: null, requirement: 'exempt (SC 1.4.3 inactive; 3:1 readability target)', note: 'exempt' },
  { fg: 'border', bg: 'surface', minRatio: null, requirement: 'decorative separator (exempt SC 1.4.11)', note: 'decorative' },
]

export function evaluatePairs(css: string = tokensCss): EvaluatedPair[] {
  const themes = parseThemeTokens(css)
  const results: EvaluatedPair[] = []
  for (const theme of ['light', 'dark'] as const) {
    const tokens = themes[theme]
    for (const pair of PAIRS) {
      const fgHex = tokens[pair.fg]
      const bgHex = tokens[pair.bg]
      if (!fgHex || !bgHex) {
        throw new Error(`Missing token in ${theme}: --${!fgHex ? pair.fg : pair.bg}`)
      }
      const ratio = contrastRatio(fgHex, bgHex)
      const status: EvaluatedPair['status'] = pair.minRatio !== null ? (ratio >= pair.minRatio ? 'PASS' : 'FAIL') : pair.note === 'decorative' ? 'DECORATIVE' : 'EXEMPT'
      results.push({ ...pair, theme, fgHex, bgHex, ratio, status })
    }
  }
  return results
}

export function formatMarkdownTable(rows: EvaluatedPair[] = evaluatePairs()): string {
  const header = '| Theme | FG token | BG token | FG | BG | Ratio | Requirement | Pass/Fail |\n|---|---|---|---|---|---:|---|---|'
  const lines = rows.map((r) => `| ${r.theme} | \`--${r.fg}\` | \`--${r.bg}\` | \`${r.fgHex}\` | \`${r.bgHex}\` | ${r.ratio.toFixed(2)}:1 | ${r.requirement} | ${r.status} |`)
  return [header, ...lines].join('\n')
}
