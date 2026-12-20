/** Small windows follow the theme chosen in the main one, also when it changes while they are hidden. */
export function followTheme(): void {
  const system = matchMedia('(prefers-color-scheme: dark)')
  const apply = (): void => {
    const mode = localStorage.getItem('steadesk-theme')
    const dark = mode === 'dark' || (mode !== 'light' && system.matches)
    document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light')
  }
  apply()
  system.addEventListener('change', apply)
  window.addEventListener('storage', apply)
}
