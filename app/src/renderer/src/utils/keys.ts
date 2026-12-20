import type { KeyProvider } from '../api'

export const KEY_NOTE =
  'Tasks are billed to your account with the provider. The key is saved on this computer and sent only to that provider.'

export function keyStatus(p: KeyProvider): string {
  if (!p.configured) return 'No key yet'
  if (p.from_environment) return "Uses the key set in your system's environment. Change it there."
  return p.ending ? `Key ending in ${p.ending}` : 'Key saved'
}

/** Saved, but the provider couldn't be asked whether it works. */
export function uncheckedKey(label: string): string {
  return `The key is saved, but Steadesk couldn't check it with ${label}. If tasks fail, check the key in Settings.`
}
