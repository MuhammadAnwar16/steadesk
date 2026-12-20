import { useCallback, useEffect, useState } from 'react'
import { fetchPermissions, requestPermission, type SystemPermission } from '../api'
import { IS_MAC } from '../utils/platform'

const POLL_MS = 3000
const LINGER_MS = 2500

/** What macOS still has to allow. `null` until checked, and always on Windows. */
export function usePermissions(backendReady: boolean) {
  const [permissions, setPermissions] = useState<SystemPermission[] | null>(null)
  /** Something was missing when Steadesk first looked */
  const [needed, setNeeded] = useState(false)
  const [dismissed, setDismissed] = useState(false)
  const [busyId, setBusyId] = useState<string | null>(null)
  const missing = !!permissions?.some((p) => !p.granted)

  const check = useCallback(
    () =>
      fetchPermissions().then(
        (data) => {
          setPermissions(data.permissions)
          if (data.permissions.some((p) => !p.granted)) setNeeded(true)
        },
        () => {} // Unreachable: asked again when the backend is ready
      ),
    []
  )

  useEffect(() => {
    if (IS_MAC && backendReady) void check()
  }, [backendReady, check])

  useEffect(() => {
    if (!missing || dismissed) return
    const id = setInterval(() => void check(), POLL_MS)
    return () => clearInterval(id)
  }, [missing, dismissed, check])

  // Once everything is on, say so briefly and get out of the way
  useEffect(() => {
    if (!needed || missing) return
    const id = setTimeout(() => setDismissed(true), LINGER_MS)
    return () => clearTimeout(id)
  }, [needed, missing])

  const grant = async (p: SystemPermission): Promise<void> => {
    setBusyId(p.id)
    try {
      await requestPermission(p.id).catch(() => {})
      // macOS only prompts once; after a denial the user has to flip the switch in Settings.
      await window.windowAPI.openSystemSettings(p.settings_url)
    } finally {
      setBusyId(null)
      void check()
    }
  }

  return {
    permissions: permissions ?? [],
    missing,
    busyId,
    grant,
    show: backendReady && needed && !dismissed,
    dismiss: () => setDismissed(true)
  }
}
