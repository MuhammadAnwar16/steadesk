import { useEffect, useState, type ReactNode } from 'react'
import { ThemeContext, type ThemeMode } from '../hooks/useTheme'

const KEY = 'steadesk-theme'

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [mode, setMode] = useState<ThemeMode>(() => {
    const stored = localStorage.getItem(KEY)
    return stored === 'dark' || stored === 'light' ? stored : 'system'
  })

  useEffect(() => {
    localStorage.setItem(KEY, mode)
    const system = matchMedia('(prefers-color-scheme: dark)')
    const apply = () => {
      const resolved = mode === 'system' ? (system.matches ? 'dark' : 'light') : mode
      document.documentElement.setAttribute('data-theme', resolved)
      void window.windowAPI?.setTheme(mode, resolved)
    }
    apply()
    if (mode !== 'system') return
    system.addEventListener('change', apply)
    return () => system.removeEventListener('change', apply)
  }, [mode])

  return <ThemeContext.Provider value={{ mode, setMode }}>{children}</ThemeContext.Provider>
}
