import { oneShot, parseScenario } from './scenario'

describe('scenario parsing', () => {
  it('parses comma-separated known flags and ignores unknown ones', () => {
    const sc = parseScenario('?scenario=capture-timeout,submit-fail,bogus&fresh=1')
    expect([...sc.flags].sort()).toEqual(['capture-timeout', 'submit-fail'])
    expect(sc.fresh).toBe(true)
  })
  it('defaults to no flags and not fresh', () => {
    const sc = parseScenario('')
    expect(sc.flags.size).toBe(0)
    expect(sc.fresh).toBe(false)
  })
  it('oneShot fires once only when the flag is set', () => {
    const f = oneShot(parseScenario('?scenario=save-fail'), 'save-fail')
    expect([f(), f()]).toEqual([true, false])
    expect(oneShot(parseScenario(''), 'save-fail')()).toBe(false)
  })
})
