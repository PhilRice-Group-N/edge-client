// Applies the browser-local theme before first paint. Same key and rule as services/mock/settings.ts getTheme().
try {
  if (localStorage.getItem('gv.theme') === 'light') document.documentElement.classList.remove('dark')
} catch {
  /* keep dark */
}
