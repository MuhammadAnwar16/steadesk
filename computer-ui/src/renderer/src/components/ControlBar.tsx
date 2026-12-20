import { useEffect, useState } from 'react'
import { Pause, Play, Square } from 'lucide-react'

type State = Awaited<ReturnType<typeof window.barAPI.getState>>

const STOP_KEYS = window.barAPI.platform === 'darwin' ? '⇧⌘.' : 'Ctrl+Shift+.'

const TITLES: Record<State['phase'], string> = {
  idle: '',
  working: 'Steadesk is working',
  waiting: 'Steadesk needs your approval',
  paused: 'Paused',
  stopping: 'Stopping…'
}

/** Always-on-top bar while a task works in other apps. */
export default function ControlBar() {
  const [state, setState] = useState<State | null>(null)
  useEffect(() => {
    void window.barAPI.getState().then((s) => setState((now) => now ?? s))
    window.barAPI.onState(setState)
  }, [])
  if (!state || state.phase === 'idle') return null

  const { phase, query, detail } = state
  const paused = phase === 'paused'
  const waiting = phase === 'waiting'
  return (
    <div className="bar" role="group" aria-label="Steadesk controls">
      <span className={`lamp lamp-${waiting ? 'waiting' : paused ? 'idle' : 'working'}`} />
      <button
        type="button"
        className="bar-text"
        title="Show Steadesk"
        onClick={() => window.barAPI.send('show')}
      >
        <strong role="status">{TITLES[phase]}</strong>
        <span className="truncate">{detail || query}</span>
      </button>
      {waiting ? (
        <button
          type="button"
          className="btn btn-primary btn-sm"
          onClick={() => window.barAPI.send('show')}
        >
          Review
        </button>
      ) : (
        <button
          type="button"
          className="icon-btn"
          disabled={phase === 'stopping'}
          aria-label={paused ? 'Resume' : 'Pause'}
          title={paused ? 'Resume' : 'Pause'}
          onClick={() => window.barAPI.send('pause')}
        >
          {paused ? <Play size={15} /> : <Pause size={15} />}
        </button>
      )}
      <button
        type="button"
        className="btn btn-secondary btn-sm"
        disabled={phase === 'stopping'}
        title={`Stop (${STOP_KEYS})`}
        onClick={() => window.barAPI.send('stop')}
      >
        <Square size={10} fill="currentColor" />
        Stop
      </button>
    </div>
  )
}
