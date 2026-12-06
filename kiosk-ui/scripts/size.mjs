// Prints gzipped size of the initial JS (the script tags and modulepreloads referenced by dist/index.html).
import { readFileSync, readdirSync } from 'node:fs'
import { gzipSync } from 'node:zlib'
import { join } from 'node:path'

const dist = new URL('../dist/', import.meta.url).pathname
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
