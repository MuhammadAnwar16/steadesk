export const IS_MAC = window.windowAPI?.platform === 'darwin'

/** "mod+shift+c" → ["⇧", "⌘", "C"] on macOS, ["Ctrl", "Shift", "C"] elsewhere. */
export function keysFor(combo: string): string[] {
  const keys = combo.split('+')
  const has = (k: string): boolean => keys.includes(k)
  const last = keys[keys.length - 1]
  const named: Record<string, string> = { enter: IS_MAC ? '↩' : 'Enter', space: 'Space' }
  const key = named[last] ?? last.toUpperCase()
  return IS_MAC
    ? [has('shift') && '⇧', has('mod') && '⌘', key].filter((k) => typeof k === 'string')
    : [has('mod') && 'Ctrl', has('shift') && 'Shift', key].filter((k) => typeof k === 'string')
}

/** One string for tooltips and menus: "⌘N" or "Ctrl+N". */
export const shortcut = (combo: string): string => keysFor(combo).join(IS_MAC ? '' : '+')
