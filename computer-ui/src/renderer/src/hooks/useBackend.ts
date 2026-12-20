import { useEffect, useState } from 'react'
import { getBackendInfo, onBackendStatus, restartBackend, type BackendInfo } from '../api'

/** Live backend status from the main process (starting → ready | failed) + a retry action. */
export function useBackend(): { info: BackendInfo | null; retry: () => void } {
  const [info, setInfo] = useState<BackendInfo | null>(null)

  useEffect(() => {
    let cancelled = false
    const unsub = onBackendStatus((next) => setInfo(next))
    getBackendInfo().then((i) => {
      if (!cancelled) setInfo(i)
    })
    return () => {
      cancelled = true
      unsub()
    }
  }, [])

  const retry = (): void => {
    setInfo((prev) => (prev ? { ...prev, status: 'starting', error: undefined } : prev))
    restartBackend().catch(() => {})
  }

  return { info, retry }
}
