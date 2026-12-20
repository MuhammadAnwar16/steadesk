import { describe, expect, it } from 'vitest'
import type { SavedTask } from '../api'
import { describeSchedule, dueTask, LATE_MS } from './schedule'

const task = (id: string, next_run: string | null): SavedTask => ({
  id,
  title: id,
  query: id,
  schedule: null,
  next_run,
  last_run: null,
  missed: null
})

describe('schedules', () => {
  it('reads naturally', () => {
    expect(describeSchedule(null)).toBe('Runs when you start it')
    expect(describeSchedule({ days: [0, 1, 2, 3, 4], time: '09:00' })).toBe('Weekdays at 09:00')
    expect(describeSchedule({ days: [4], time: '17:30' })).toBe('Every Friday at 17:30')
    expect(describeSchedule({ days: [0, 2], time: '08:00' })).toBe('Mon, Wed at 08:00')
  })
  it('finds the earliest due task and whether it is late', () => {
    const at = Date.parse('2026-12-14T09:00:00')
    const tasks = [
      task('b', '2026-12-14T09:00:00'),
      task('a', '2026-12-14T08:59:00'),
      task('c', null)
    ]
    expect(dueTask(tasks, at - 120_000)).toBeNull()
    expect(dueTask(tasks, at)).toMatchObject({ task: { id: 'a' }, late: false })
    expect(dueTask(tasks, at + LATE_MS)).toMatchObject({ task: { id: 'a' }, late: true })
  })
})
