// Applies the browser-local theme before first paint. Same key and rule as services/theme.ts getTheme().
try {
  if (localStorage.getItem('gv.theme') === 'light') document.documentElement.classList.remove('dark')
} catch {
  /* keep dark */
}
