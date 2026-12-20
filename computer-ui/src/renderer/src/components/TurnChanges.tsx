import { useEffect, useState } from 'react'
import { Undo2 } from 'lucide-react'
import { fetchChanges, undoChanges, type ChangeEntry } from '../api'

const VERBS: Record<ChangeEntry['action'], string> = {
  move: 'Moved',
  copy: 'Copied',
  trash: 'Moved to the Trash',
  make_folder: 'Made folder',
  write: 'Wrote'
}

const name = (path: string | null): string => path?.split(/[\\/]/).pop() ?? ''

function describe(c: ChangeEntry): string {
  if (c.action === 'trash') return name(c.from)
  if (c.action === 'move' || c.action === 'copy') return `${name(c.from)} → ${c.to}`
  return name(c.to)
}

/** Files a finished task changed, with a way back. Shows nothing when there are none. */
export default function TurnChanges({ sessionId, taskId }: { sessionId: string; taskId: string }) {
  const [changes, setChanges] = useState<ChangeEntry[]>([])
  const [failed, setFailed] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let current = true
    fetchChanges(sessionId).then(
      (list) => current && setChanges(list.filter((c) => c.task_id === taskId)),
      () => {}
    )
    return () => {
      current = false
    }
  }, [sessionId, taskId])

  const undo = async (ids: string[]): Promise<void> => {
    setBusy(true)
    try {
      const result = await undoChanges(sessionId, ids)
      setChanges(result.changes.filter((c) => c.task_id === taskId))
      setFailed(Object.fromEntries(result.failed.map((f) => [f.id, f.error])))
    } catch (e) {
      setFailed({ [ids[0]]: e instanceof Error ? e.message : "Couldn't undo this." })
    }
    setBusy(false)
  }

  if (changes.length === 0) return null
  const open = changes.filter((c) => c.can_undo)
  return (
    <section className="changes" aria-label="Changed files">
      <div className="changes-head">
        <strong>{changes.length === 1 ? '1 file change' : `${changes.length} file changes`}</strong>
        {open.length > 1 && (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={busy}
            onClick={() => void undo(open.map((c) => c.id))}
          >
            <Undo2 size={13} />
            Undo all
          </button>
        )}
      </div>
      <ul>
        {changes.map((c) => (
          <li key={c.id}>
            <span className={`truncate${c.undone ? ' change-undone' : ''}`} title={c.to ?? c.from!}>
              {VERBS[c.action]} <span className="change-name">{describe(c)}</span>
            </span>
            {c.can_undo ? (
              <button
                type="button"
                className="btn btn-quiet btn-sm"
                disabled={busy}
                aria-label={`Undo: ${VERBS[c.action]} ${describe(c)}`}
                onClick={() => void undo([c.id])}
              >
                Undo
              </button>
            ) : (
              <span className="change-state">{c.undone ? 'Undone' : 'In the Recycle Bin'}</span>
            )}
            {failed[c.id] && <p className="form-error">{failed[c.id]}</p>}
          </li>
        ))}
      </ul>
    </section>
  )
}
