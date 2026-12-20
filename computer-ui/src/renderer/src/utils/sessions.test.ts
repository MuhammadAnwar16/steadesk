import { describe, expect, it } from 'vitest'
import type { SessionMeta } from '../types'
import { groupSessions, sessionCost } from './sessions'

const now = new Date(2026, 11, 14, 10)
const chat = (title: string, day: number, hour = 9): SessionMeta => ({
  id: title,
  title,
  created_at: '',
  updated_at: new Date(2026, 11, day, hour).toISOString(),
  status: 'done'
})

describe('groupSessions', () => {
  it('groups by day, newest first, and drops empty groups', () => {
    const groups = groupSessions(
      [chat('old', 1), chat('early', 14, 1), chat('late', 14, 8), chat('yesterday', 13, 23)],
      '',
      now
    )
    expect(groups.map((g) => [g.label, g.sessions.map((s) => s.title)])).toEqual([
      ['Today', ['late', 'early']],
      ['Yesterday', ['yesterday']],
      ['Older', ['old']]
    ])
  })

  it('searches titles without case', () => {
    expect(groupSessions([chat('Tidy Desktop', 14), chat('Invoices', 14)], ' desk', now)).toEqual([
      { label: 'Today', sessions: [expect.objectContaining({ title: 'Tidy Desktop' })] }
    ])
  })

  it('keeps chats with a damaged date', () => {
    const bad = { ...chat('bad', 14), updated_at: 'nope' }
    expect(groupSessions([bad], '', now)[0].label).toBe('Older')
  })
})

describe('sessionCost', () => {
  it('marks totals that miss unpriced usage', () => {
    const usage = { total_tokens: 10, cost_usd: 0.12, tasks: 1, cost_partial: true }
    expect(sessionCost({ ...chat('a', 14), usage })).toBe('$0.12+')
    expect(sessionCost(chat('a', 14))).toBeNull()
  })
})
