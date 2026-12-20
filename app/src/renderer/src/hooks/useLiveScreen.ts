import { useEffect, useState } from 'react'
import { fetchLiveScreenshot } from '../api'

/** Pause between the end of one capture and the start of the next. */
export const LIVE_POLL_GAP_MS = 1500

export type LiveScreenError = 'permission' | 'failed'

/**
 * Polls GET /api/screenshot while `active`, one request at a time with a
 * ~1.5s gap after each completes. Pauses while the window is hidden and stops
 * (aborting any in-flight request) when `active` turns false or on unmount.
 * Each frame becomes an object URL; the previous one is revoked once replaced.
 */
export function useLiveScreen(active: boolean): {
  url: string | null
  error: LiveScreenError | null
  detail?: string
} {
  const [url, setUrl] = useState<string | null>(null)
  const [error, setError] = useState<LiveScreenError | null>(null)
  const [detail, setDetail] = useState<string | undefined>()

  useEffect(() => {
    if (!active) return
    const ctrl = new AbortController()
    let current: string | null = null
    let timer: ReturnType<typeof setTimeout> | null = null
    let wakeVisible: (() => void) | null = null

    const sleep = (ms: number) =>
      new Promise<void>((res) => {
        timer = setTimeout(res, ms)
      })

    const whenVisible = () =>
      new Promise<void>((res) => {
        if (!document.hidden) return res()
        wakeVisible = res
      })

    const onVisibility = () => {
      if (!document.hidden && wakeVisible) {
        const w = wakeVisible
        wakeVisible = null
        w()
      }
    }
    document.addEventListener('visibilitychange', onVisibility)

    const loop = async () => {
      while (!ctrl.signal.aborted) {
        await whenVisible()
        if (ctrl.signal.aborted) return
        try {
          const shot = await fetchLiveScreenshot(960, 70, ctrl.signal)
          if (ctrl.signal.aborted) return
          if (shot.ok) {
            const next = URL.createObjectURL(shot.blob)
            const prev = current
            current = next
            setUrl(next)
            setError(null)
            setDetail(undefined)
            // Let React swap the <img> before the old URL goes away
            if (prev) setTimeout(() => URL.revokeObjectURL(prev), 1000)
          } else {
            setError(shot.status === 503 ? 'permission' : 'failed')
            setDetail(shot.detail)
          }
        } catch {
          if (ctrl.signal.aborted) return
          setError('failed')
          setDetail(undefined)
        }
        await sleep(LIVE_POLL_GAP_MS)
      }
    }
    void loop()

    return () => {
      ctrl.abort()
      if (timer) clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisibility)
      wakeVisible = null
      // The <img> unmounts / resets with this effect, so the last frame can go now
      if (current) URL.revokeObjectURL(current)
      setUrl(null)
      setError(null)
      setDetail(undefined)
    }
  }, [active])

  return { url, error, detail }
}
