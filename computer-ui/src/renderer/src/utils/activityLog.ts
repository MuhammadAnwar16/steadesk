import type { ActivityEntry } from '../api'
import { describeAction } from './actionLabels'

export type ActivityFilter = 'changes' | 'all'

const ANSWERS: Record<string, string> = {
  approve: 'You approved',
  always: 'You approved for the chat',
  deny: 'You denied',
  expired: 'Not answered'
}

export interface ActivityRow {
  key: string
  sessionId: string
  chat: string
  time: string
  what: string
  detail: string
  failed: boolean
}

/** Rows to show. "Changes" keeps what could change something, plus your answers. */
export function activityRows(entries: ActivityEntry[], filter: ActivityFilter): ActivityRow[] {
  return entries.flatMap((e, i) => {
    const base = { key: `${e.time}-${i}`, sessionId: e.session_id, chat: e.chat, time: e.time }
    if (e.type === 'approval') {
      const what = ANSWERS[e.approval?.decision ?? ''] ?? 'Not answered'
      return [{ ...base, what, detail: e.approval?.summary ?? '', failed: false }]
    }
    if (filter === 'changes' && e.tier !== 'write') return []
    const about = e.action && describeAction(e.action)
    if (!about) return []
    return [{ ...base, what: about.verb, detail: about.detail ?? '', failed: !!e.is_error }]
  })
}

/** A cell that starts like a formula would run in a spreadsheet, so it gets a quote in front. */
function cell(value: string): string {
  const safe = /^[=+\-@\t\r]/.test(value) ? `'${value}` : value
  return `"${safe.replace(/"/g, '""')}"`
}

export function activityCsv(rows: ActivityRow[]): string {
  const lines = rows.map((r) =>
    [r.time, r.chat, r.what, r.detail, r.failed ? 'failed' : 'ok'].map(cell).join(',')
  )
  return ['Time,Chat,Action,Detail,Outcome', ...lines].join('\r\n') + '\r\n'
}
