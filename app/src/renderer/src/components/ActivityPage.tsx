import { useEffect, useMemo, useState } from 'react'
import { Download } from 'lucide-react'
import { fetchActivity, type ActivityEntry } from '../api'
import { activityCsv, activityRows, type ActivityFilter } from '../utils/activityLog'
import Segmented from './Segmented'

const LIMIT = 2000
const SHOWN = 300

/** Everything Steadesk did in any chat, with your answers, newest first. */
export default function ActivityPage({ onOpenChat }: { onOpenChat: (id: string) => void }) {
  const [entries, setEntries] = useState<ActivityEntry[] | null>(null)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState<ActivityFilter>('changes')
  const [shown, setShown] = useState(SHOWN)

  useEffect(() => {
    fetchActivity(LIMIT).then(setEntries, (e: Error) => setError(e.message))
  }, [])

  const rows = useMemo(() => activityRows(entries ?? [], filter), [entries, filter])
  const days = useMemo(() => {
    const groups: { day: string; rows: typeof rows }[] = []
    for (const row of rows.slice(0, shown)) {
      const day = new Date(row.time).toLocaleDateString(undefined, {
        weekday: 'long',
        day: 'numeric',
        month: 'long',
        year: 'numeric'
      })
      if (groups.at(-1)?.day === day) groups.at(-1)!.rows.push(row)
      else groups.push({ day, rows: [row] })
    }
    return groups
  }, [rows, shown])

  const save = (): void => {
    const url = URL.createObjectURL(new Blob(['﻿', activityCsv(rows)], { type: 'text/csv' }))
    const link = document.createElement('a')
    link.href = url
    link.download = 'steadesk-activity.csv'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 10_000)
  }

  return (
    <div className="page">
      <h1>Activity</h1>
      <p className="page-intro">
        What Steadesk did in all your chats. Deleting a chat removes its entries.
      </p>
      <div className="page-tools">
        <Segmented
          label="Show"
          value={filter}
          options={[
            { value: 'changes', label: 'Changes' },
            { value: 'all', label: 'Everything' }
          ]}
          onChange={setFilter}
        />
        <button
          type="button"
          className="btn btn-secondary"
          disabled={rows.length === 0}
          onClick={save}
        >
          <Download size={14} />
          Export CSV
        </button>
      </div>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {entries && rows.length === 0 && (
        <p className="page-empty">
          {entries.length
            ? 'Steadesk hasn’t changed anything. “Everything” also shows what it looked at.'
            : 'Nothing yet. Once Steadesk has worked on a task, every step is listed here.'}
        </p>
      )}
      {days.map((group) => (
        <section key={group.day} aria-label={group.day} className="log-day">
          <h2>{group.day}</h2>
          <ul>
            {group.rows.map((row) => (
              <li key={row.key}>
                <button type="button" className="log-row" onClick={() => onOpenChat(row.sessionId)}>
                  <time className="tabular" dateTime={row.time}>
                    {new Date(row.time).toLocaleTimeString([], {
                      hour: '2-digit',
                      minute: '2-digit'
                    })}
                  </time>
                  <span className="log-what truncate">
                    <span className={row.failed ? 'log-failed' : undefined}>
                      {row.what}
                      {row.failed && ' (failed)'}
                    </span>{' '}
                    <span className="log-detail">{row.detail}</span>
                  </span>
                  <span className="log-chat truncate">{row.chat}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {rows.length > shown && (
        <button type="button" className="btn btn-secondary" onClick={() => setShown(shown + SHOWN)}>
          Show more
        </button>
      )}
    </div>
  )
}
