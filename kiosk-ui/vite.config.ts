/// <reference types="vitest/config" />
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { fileURLToPath, URL } from 'node:url'

// `build` (production) and `--mode http` talk to the edge service; dev, test and `--mode mock` use the mocks.
export default defineConfig(({ mode }) => ({
  base: './',
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  define: { 'import.meta.env.VITE_EDGE_SERVICES': JSON.stringify(mode === 'production' || mode === 'http' ? 'http' : 'mock') },
  // Same-origin in dev too: the browser only ever sees :5180, which forwards /local to the edge service.
  server: { port: 5180, strictPort: true, proxy: { '/local': process.env.GV_EDGE_URL ?? 'http://127.0.0.1:8010' } },
  preview: { port: 4180, strictPort: true },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
  },
}))
