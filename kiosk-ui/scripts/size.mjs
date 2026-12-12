// Prints gzipped size of the initial JS (the script tags and modulepreloads referenced by dist/index.html),
// then checks the shipped HTTP bundle: no mock code, no secret.
import { readFileSync, readdirSync } from 'node:fs'
import { gzipSync } from 'node:zlib'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const dist = fileURLToPath(new URL('../dist/', import.meta.url))
const html = readFileSync(join(dist, 'index.html'), 'utf8')
const initial = [...html.matchAll(/(?:src|href)="\.\/(assets\/[^"]+\.js)"/g)].map((m) => m[1])
const kb = (n) => (n / 1024).toFixed(2)
let total = 0
for (const f of initial) {
  const size = gzipSync(readFileSync(join(dist, f))).length
  total += size
  console.log(`  ${f}: ${kb(size)} KB gzip`)
}
const all = readdirSync(join(dist, 'assets')).filter((f) => f.endsWith('.js'))
console.log(`Initial JS (gzip): ${kb(total)} KB across ${initial.length} file(s); ${all.length} JS chunks total`)
const target = 130
console.log(`Target: ${target} KB -> ${total / 1024 <= target ? 'within target' : 'OVER target'}`)

const code = all.map((f) => readFileSync(join(dist, 'assets', f), 'utf8')).join('\n')
const forbidden = {
  'mock services (build with `npm run build`, not build:mock)': /regions-loading-slow|Simulate button/,
  'an environment variable name': /\b(?:GV_EDGE_|VITE_)[A-Z_]+/,
  'a device token or secret field': /device[_-]?(?:token|secret)\b|deviceSecret(?!Set)/i,
}
const found = Object.entries(forbidden).filter(([, re]) => re.test(code))
for (const [what] of found) console.error(`Bundle check failed: dist contains ${what}`)
if (found.length) process.exit(1)
console.log('Bundle checks: no mock code, no env names, no secret fields')
