import { describeAction } from './actionLabels'
import { isActive, needsYou, type LiveTurn } from './turn'

/** What the always-on-top bar shows for the running task. */
export function taskState(live: LiveTurn | null): {
  phase: 'idle' | 'working' | 'waiting' | 'paused' | 'stopping'
  query: string
  detail: string
} {
  if (!live || !isActive(live)) return { phase: 'idle', query: '', detail: '' }
  const { query } = live
  if (live.stopping) return { phase: 'stopping', query, detail: '' }
  if (needsYou(live)) {
    const request = live.approvals.find((a) => !a.decision)
    return { phase: 'waiting', query, detail: request?.reason ?? '' }
  }
  if (live.paused)
    return { phase: 'paused', query, detail: live.pauseReason ?? 'Resume when you are ready' }
  const action = live.steps.at(-1)?.action
  const last = action && describeAction(action)
  return {
    phase: 'working',
    query,
    detail: last ? [last.verb, last.detail].filter(Boolean).join(' ') : ''
  }
}
