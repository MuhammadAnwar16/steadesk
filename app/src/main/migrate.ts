import { cpSync, existsSync } from 'fs'
import { dirname, join } from 'path'

// package.json name until the December 2026 rename; Electron named the settings folder after it.
const LEGACY_APP_FOLDER = 'medusa-frontend'

/**
 * Carries the renderer's saved settings (theme, model, budget...) over from the
 * app's previous name. Only copies when this install has no settings yet, and
 * leaves the old folder untouched. index.html then renames the keys themselves.
 * Must run before the first window opens the storage.
 */
export function copyLegacySettings(userData: string): boolean {
  const from = join(dirname(userData), LEGACY_APP_FOLDER, 'Local Storage')
  const to = join(userData, 'Local Storage')
  if (existsSync(to) || !existsSync(from)) return false
  try {
    cpSync(from, to, { recursive: true, filter: (src) => !src.endsWith('LOCK') })
    return true
  } catch (err) {
    console.warn('Could not carry over settings from the previous app name:', err)
    return false
  }
}
