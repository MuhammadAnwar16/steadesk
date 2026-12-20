import { useEffect, useLayoutEffect, useRef } from 'react'
import { isActive, needsYou, type LiveTurn } from '../utils/turn'

/** A system notification, unless you are already looking at Steadesk. Clicking it opens the window. */
export function notifyUnfocused(title: string, body: string, onOpen?: () => void): void {
  if (document.hasFocus()) return
  const note = new Notification(title, { body: body.slice(0, 120) })
  note.onclick = () => {
    void window.windowAPI.focusWindow()
    onOpen?.()
  }
}

/**
 * Tells you when the task needs an approval or has ended while you are in
 * another app. The message names the task but not the command, because
 * notifications can show on a locked screen.
 */
export function useAlerts(live: LiveTurn | null, enabled: boolean, onOpen: () => void): void {
  const waiting = live?.approvals.find((a) => !a.decision)?.id
  const state = !live
    ? ''
    : needsYou(live)
      ? `${live.key}:waiting:${waiting}`
      : isActive(live)
        ? `${live.key}:running`
        : `${live.key}:${live.status}`
  const last = useRef(state)
  const open = useRef(onOpen)
  useLayoutEffect(() => {
    open.current = onOpen
  })

  useEffect(() => {
    if (state === last.current) return
    last.current = state
    if (!enabled || !live || state.endsWith(':running') || live.error === 'stopped') return
    if (document.hasFocus()) return

    const title = needsYou(live)
      ? 'Steadesk needs your approval'
      : live.status === 'done'
        ? 'Steadesk finished'
        : "Steadesk couldn't finish"
    notifyUnfocused(title, live.query, () => open.current())
    if (needsYou(live)) void window.windowAPI.requestAttention()
  }, [state, enabled, live])
}
