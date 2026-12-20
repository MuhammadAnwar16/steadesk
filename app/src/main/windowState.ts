import { app, screen, type BrowserWindow, type Rectangle } from 'electron'
import { readFileSync, writeFileSync } from 'fs'
import { join } from 'path'

export interface WindowState {
  bounds: Partial<Rectangle> & { width: number; height: number }
  maximized: boolean
}

const DEFAULT: WindowState = { bounds: { width: 1180, height: 780 }, maximized: false }

const file = (): string => join(app.getPath('userData'), 'window.json')

/** Checks a saved state against the displays connected now; falls back to the default size. */
export function validState(raw: unknown, displays: Rectangle[]): WindowState {
  const b = (raw as WindowState | null)?.bounds
  if (!b || ![b.x, b.y, b.width, b.height].every((n) => Number.isFinite(n))) return DEFAULT
  const { x, y, width, height } = b as Rectangle
  // Enough of the title bar must be on a screen to grab it.
  const reachable = displays.some(
    (d) => x + width - 100 > d.x && x + 100 < d.x + d.width && y >= d.y && y + 40 < d.y + d.height
  )
  if (!reachable || width < 400 || height < 300) return DEFAULT
  return { bounds: { x, y, width, height }, maximized: !!(raw as WindowState).maximized }
}

export function loadWindowState(): WindowState {
  try {
    return validState(
      JSON.parse(readFileSync(file(), 'utf8')),
      screen.getAllDisplays().map((d) => d.workArea)
    )
  } catch {
    return DEFAULT // first launch, or an unreadable file
  }
}

/** Remembers size and position when the window closes. */
export function trackWindowState(win: BrowserWindow): void {
  win.on('close', () => {
    try {
      const state = { bounds: win.getNormalBounds(), maximized: win.isMaximized() }
      writeFileSync(file(), JSON.stringify(state))
    } catch (err) {
      console.warn('Could not save the window position:', err)
    }
  })
}
