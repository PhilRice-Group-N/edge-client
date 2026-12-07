import { describe, expect, it } from 'vitest'
import { PAIRS, contrastRatio, evaluatePairs, formatMarkdownTable, parseThemeTokens } from './contrast'

describe('WCAG AA token contrast', () => {
  const themes = parseThemeTokens()
  const evaluated = evaluatePairs()

  it('computes canonical black/white contrast as 21:1', () => {
    expect(contrastRatio('#000000', '#ffffff')).toBeCloseTo(21, 2)
  })

  for (const theme of ['light', 'dark'] as const) {
    describe(`${theme} theme`, () => {
      for (const pair of PAIRS.filter((p) => p.minRatio !== null)) {
        it(`--${pair.fg} on --${pair.bg} meets ${pair.requirement}`, () => {
          const fgHex = themes[theme][pair.fg]
          const bgHex = themes[theme][pair.bg]
          expect(fgHex, `missing --${pair.fg}`).toBeDefined()
          expect(bgHex, `missing --${pair.bg}`).toBeDefined()
          const ratio = contrastRatio(fgHex, bgHex)
          expect(ratio, `${theme} --${pair.fg} (${fgHex}) on --${pair.bg} (${bgHex}) = ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(pair.minRatio!)
        })
      }

      it('reports disabled and decorative rows without failing gates', () => {
        const exempt = evaluated.find((r) => r.theme === theme && r.note === 'exempt')
        const decorative = evaluated.find((r) => r.theme === theme && r.note === 'decorative')
        expect(exempt?.status).toBe('EXEMPT')
        expect(decorative?.status).toBe('DECORATIVE')
      })
    })
  }

  it('prints markdown contrast table when CONTRAST_TABLE=1', () => {
    const table = formatMarkdownTable(evaluated)
    expect(table).toContain('| Theme | FG token | BG token |')
    if (process.env.CONTRAST_TABLE === '1') {
      console.info(`\n${table}\n`)
    }
  })
})
