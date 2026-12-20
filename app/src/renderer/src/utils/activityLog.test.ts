import { describe, expect, it } from 'vitest'
import type { ActivityEntry } from '../api'
import { activityCsv, activityRows } from './activityLog'

const step = (command: string, tier: string): ActivityEntry => ({
  session_id: 's',
  chat: '=Chat "1"',
  type: 'step',
  time: '2026-12-14T09:00:00',
  action: { name: 'shell', params: { command } },
  tier
})
const answer: ActivityEntry = {
  session_id: 's',
  chat: 'Chat',
  type: 'approval',
  time: '2026-12-14T08:00:00',
  approval: { decision: 'deny', summary: 'rm a' }
}

describe('activity log', () => {
  it('filters to changes and answers', () => {
    const entries = [step('ls', 'read'), step('mv a b', 'write'), answer]
    expect(activityRows(entries, 'all')).toHaveLength(3)
    expect(activityRows(entries, 'changes').map((r) => `${r.what} ${r.detail}`)).toEqual([
      'Ran mv a b',
      'You denied rm a'
    ])
  })
  it('exports cells a spreadsheet will not run', () => {
    const csv = activityCsv(activityRows([step('ls', 'read')], 'all'))
    expect(csv.split('\r\n')[1]).toBe(`"2026-12-14T09:00:00","'=Chat ""1""","Ran","ls","ok"`)
  })
})
