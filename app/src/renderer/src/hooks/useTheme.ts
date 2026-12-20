import { createContext, useContext } from 'react'

export type ThemeMode = 'system' | 'light' | 'dark'

interface ThemeContextValue {
  mode: ThemeMode
  setMode: (mode: ThemeMode) => void
}

/** Provided by `ThemeProvider` (context/ThemeContext.tsx). */
export const ThemeContext = createContext<ThemeContextValue>({ mode: 'system', setMode: () => {} })

export function useTheme(): ThemeContextValue {
  return useContext(ThemeContext)
}
