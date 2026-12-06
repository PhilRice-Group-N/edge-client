function rng(seed: number) {
  let s = seed >>> 0
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0
    return s / 4294967296
  }
}

/** Seeded procedural SVG data URL. RGB: warm kernels on dark. NIR: grayscale of the same layout. */
export function syntheticImage(seed: number, kind: 'rgb' | 'nir'): string {
  const r = rng(seed * 7919 + 13)
  const bg = kind === 'rgb' ? '#1b1712' : '#101010'
  let body = ''
  for (let i = 0; i < 24; i++) {
    const x = 20 + r() * 260
    const y = 15 + r() * 170
    const rot = Math.round(r() * 180)
    const chalk = r()
    const tone = Math.round(190 + r() * 50)
    const fill =
      kind === 'rgb' ? `rgb(${tone},${Math.round(tone * 0.88)},${Math.round(tone * 0.62)})` : `rgb(${Math.round(tone * 0.8)},${Math.round(tone * 0.8)},${Math.round(tone * 0.8)})`
    body += `<ellipse cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" rx="16" ry="5" fill="${fill}" transform="rotate(${rot} ${x.toFixed(1)} ${y.toFixed(1)})"/>`
    if (chalk > 0.7)
      body += `<ellipse cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" rx="6" ry="2.5" fill="${kind === 'rgb' ? '#f4efe0' : '#eeeeee'}" opacity="0.7" transform="rotate(${rot} ${x.toFixed(1)} ${y.toFixed(1)})"/>`
  }
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 200"><rect width="300" height="200" fill="${bg}"/>${body}<text x="290" y="194" text-anchor="end" font-family="sans-serif" font-size="9" fill="#ffffff" opacity="0.6">SYNTHETIC</text></svg>`
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`
}
