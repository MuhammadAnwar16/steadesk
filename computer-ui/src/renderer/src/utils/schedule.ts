import type { SavedTask, Schedule } from '../api'

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
export const EVERY_DAY = [0, 1, 2, 3, 4, 5, 6]
export const WEEKDAYS = [0, 1, 2, 3, 4]
export const DAY_LETTERS = DAYS.map((name, day) => ({ day, name, short: name.slice(0, 2) }))

/** Started later than this, a task would surprise you: it is offered instead. */
export const LATE_MS = 10 * 60_000

export function describeSchedule(schedule: Schedule | null): string {
  if (!schedule) return 'Runs when you start it'
  const { days, time } = schedule
  if (days.length === 7) return `Every day at ${time}`
  if (String(days) === String(WEEKDAYS)) return `Weekdays at ${time}`
  if (days.length === 1) return `Every ${DAYS[days[0]]} at ${time}`
  return `${days.map((d) => DAYS[d].slice(0, 3)).join(', ')} at ${time}`
}

export type Due = { task: SavedTask; late: boolean } | null

/** The scheduled task whose time has come, the earliest first. */
export function dueTask(tasks: SavedTask[], now: number): Due {
  const due = tasks
    .filter((t) => t.next_run && Date.parse(t.next_run) <= now)
    .sort((a, b) => Date.parse(a.next_run!) - Date.parse(b.next_run!))[0]
  return due ? { task: due, late: now - Date.parse(due.next_run!) > LATE_MS } : null
}
