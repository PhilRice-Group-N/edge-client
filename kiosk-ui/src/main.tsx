import { createRoot } from 'react-dom/client'
import { RouterProvider } from '@tanstack/react-router'
import '@fontsource/poppins/400.css'
import '@fontsource/poppins/500.css'
import '@fontsource/poppins/600.css'
import '@fontsource/poppins/700.css'
import './styles/app.css'
import { router } from './router'
import { useKiosk } from './store/kiosk'

const applyTheme = (theme: string) => document.documentElement.classList.toggle('dark', theme === 'dark')

async function start() {
  await useKiosk.getState().boot()
  applyTheme(useKiosk.getState().theme)
  useKiosk.subscribe((s) => applyTheme(s.theme))
  createRoot(document.getElementById('root')!).render(<RouterProvider router={router} />)
}
void start()
