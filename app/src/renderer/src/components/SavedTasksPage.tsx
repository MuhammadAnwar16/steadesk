import { useState } from 'react'
import { CalendarClock, Pencil, Play, Plus, Trash2 } from 'lucide-react'
import type { SavedTask, SavedTaskInput } from '../api'
import { DAY_LETTERS, describeSchedule, EVERY_DAY } from '../utils/schedule'
import ConfirmDialog from './ConfirmDialog'
import Dialog from './Dialog'

interface EditorProps {
  task?: SavedTask | null
  /** Text to start from */
  query?: string
  onSave: (input: SavedTaskInput) => Promise<void>
  onClose: () => void
}

export function SavedTaskEditor({ task, query = '', onSave, onClose }: EditorProps) {
  const [title, setTitle] = useState(task?.title ?? '')
  const [text, setText] = useState(task?.query ?? query)
  const [timed, setTimed] = useState(!!task?.schedule)
  const [days, setDays] = useState(task?.schedule?.days ?? EVERY_DAY)
  const [time, setTime] = useState(task?.schedule?.time ?? '09:00')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const valid = !!text.trim() && (!timed || (days.length > 0 && !!time))

  const save = async (): Promise<void> => {
    setSaving(true)
    try {
      await onSave({
        title: (title.trim() || text.trim().replace(/\s+/g, ' ')).slice(0, 120),
        query: text.trim(),
        schedule: timed ? { days, time } : null
      })
      onClose()
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save the task.")
      setSaving(false)
    }
  }

  return (
    <Dialog label={task ? 'Change saved task' : 'Save a task'} onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (valid && !saving) void save()
        }}
      >
        <div className="dialog-body saved-form">
          <h2>{task ? 'Change saved task' : 'Save a task'}</h2>
          <label>
            What Steadesk should do
            <textarea
              className="field"
              value={text}
              rows={4}
              autoFocus
              onChange={(e) => setText(e.target.value)}
            />
          </label>
          <label>
            Name
            <input
              className="field"
              value={title}
              maxLength={120}
              placeholder="Optional"
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
          <div className="saved-timed">
            <span id="timed">Run on a schedule</span>
            <button
              type="button"
              role="switch"
              className="switch"
              aria-checked={timed}
              aria-labelledby="timed"
              onClick={() => setTimed(!timed)}
            />
          </div>
          {timed && (
            <>
              <div className="saved-when">
                <div className="days" role="group" aria-label="Days">
                  {DAY_LETTERS.map(({ day, name, short }) => (
                    <button
                      key={day}
                      type="button"
                      aria-label={name}
                      aria-pressed={days.includes(day)}
                      onClick={() =>
                        setDays((prev) =>
                          prev.includes(day)
                            ? prev.filter((d) => d !== day)
                            : [...prev, day].sort((a, b) => a - b)
                        )
                      }
                    >
                      {short}
                    </button>
                  ))}
                </div>
                <input
                  type="time"
                  className="field"
                  aria-label="Time"
                  value={time}
                  onChange={(e) => setTime(e.target.value)}
                />
              </div>
              <p className="saved-hint">
                Steadesk has to be open then, and still asks before it changes anything. You get 20
                seconds to skip it.
              </p>
            </>
          )}
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
        </div>
        <div className="dialog-actions">
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={!valid || saving}>
            Save
          </button>
        </div>
      </form>
    </Dialog>
  )
}

interface Props {
  tasks: SavedTask[]
  /** Why none can be started now */
  blocked?: string
  onRun: (task: SavedTask) => void
  onSave: (input: SavedTaskInput, id?: string) => Promise<void>
  onRemove: (id: string) => Promise<void>
}

const when = (iso: string): string =>
  new Date(iso).toLocaleString(undefined, {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit'
  })

/** Tasks to run again, by hand or at set times. */
export default function SavedTasksPage({ tasks, blocked, onRun, onSave, onRemove }: Props) {
  const [editing, setEditing] = useState<SavedTask | 'new' | null>(null)
  const [removing, setRemoving] = useState<SavedTask | null>(null)
  const [error, setError] = useState('')

  return (
    <div className="page">
      <h1>Saved tasks</h1>
      <p className="page-intro">Tasks to run again with one click, or at set times.</p>
      <div className="page-tools">
        <button type="button" className="btn btn-primary" onClick={() => setEditing('new')}>
          <Plus size={14} />
          New saved task
        </button>
      </div>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {tasks.length === 0 && (
        <p className="page-empty">
          Nothing saved yet. You can also save a question you already asked, from the button next to
          it.
        </p>
      )}
      <ul className="saved-list">
        {tasks.map((task) => (
          <li key={task.id}>
            <div className="saved-text">
              <strong className="truncate">{task.title}</strong>
              {task.query !== task.title && <p className="truncate">{task.query}</p>}
              <p className="saved-meta">
                {task.schedule && <CalendarClock size={12} aria-hidden />}
                {describeSchedule(task.schedule)}
                {task.next_run && ` · next ${when(task.next_run)}`}
                {task.last_run && ` · last run ${when(task.last_run)}`}
              </p>
            </div>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={!!blocked}
              title={blocked}
              aria-label={`Run ${task.title}`}
              onClick={() => onRun(task)}
            >
              <Play size={12} />
              Run
            </button>
            <button
              type="button"
              className="icon-btn"
              title="Change"
              aria-label={`Change ${task.title}`}
              onClick={() => setEditing(task)}
            >
              <Pencil size={14} />
            </button>
            <button
              type="button"
              className="icon-btn"
              title="Delete"
              aria-label={`Delete ${task.title}`}
              onClick={() => setRemoving(task)}
            >
              <Trash2 size={14} />
            </button>
          </li>
        ))}
      </ul>
      {editing && (
        <SavedTaskEditor
          task={editing === 'new' ? null : editing}
          onSave={(input) => onSave(input, editing === 'new' ? undefined : editing.id)}
          onClose={() => setEditing(null)}
        />
      )}
      {removing && (
        <ConfirmDialog
          title="Delete this saved task?"
          body={`“${removing.title}” won’t run again. Chats it started stay.`}
          action="Delete"
          onConfirm={() => {
            onRemove(removing.id).catch(() => setError("Couldn't delete the saved task."))
          }}
          onClose={() => setRemoving(null)}
        />
      )}
    </div>
  )
}
