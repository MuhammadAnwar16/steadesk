import { useEffect, useMemo, useState } from 'react'
import { ChevronLeft, ChevronRight, Pause, Play, X } from 'lucide-react'
import type { AgentStep } from '../types'
import { frameUrl } from '../api'
import { describeAction } from '../utils/actionLabels'
import { frameForStep } from '../utils/usage'
import Dialog from './Dialog'

const PLAY_INTERVAL_MS = 1000

interface Props {
  /** All steps of the task (grows while a live task runs) */
  steps: AgentStep[]
  sessionId: string | null
  /** The task's question, shown in the header */
  title?: string
  initialIndex?: number
  onClose: () => void
}

/**
 * Modal that steps through a task: large frame, timeline slider, step number,
 * action + key params and observation. ←/→ step, Space plays/pauses (about one
 * step per second), Esc closes. Steps without a frame show the most recent
 * earlier one with a hint.
 */
export default function ReplayViewer({
  steps,
  sessionId,
  title,
  initialIndex = 0,
  onClose
}: Props) {
  const [index, setIndex] = useState(() =>
    Math.min(Math.max(0, initialIndex), Math.max(0, steps.length - 1))
  )
  const [playRequested, setPlaying] = useState(false)
  const [failed, setFailed] = useState<Set<string>>(() => new Set())

  const last = steps.length - 1
  const playing = playRequested && index < last // stops by itself at the end
  const step = steps[index] as AgentStep | undefined
  const { frame, sourceIndex, stale } = useMemo(() => frameForStep(steps, index), [steps, index])
  const src = frame && sessionId ? frameUrl(sessionId, frame) : null
  const imgFailed = !!src && failed.has(src)

  const go = (i: number) => {
    setIndex(Math.min(Math.max(0, i), Math.max(0, last)))
  }

  // Playback: advance once a second, stop at the end
  useEffect(() => {
    if (!playing) return
    const id = setTimeout(() => go(index + 1), PLAY_INTERVAL_MS)
    return () => clearTimeout(id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing, index, last])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target
      const onSlider = target instanceof HTMLInputElement
      const by = e.key === 'ArrowLeft' ? -1 : e.key === 'ArrowRight' ? 1 : 0
      if (by && !onSlider) {
        e.preventDefault()
        setPlaying(false)
        setIndex((i) => Math.min(Math.max(0, i + by), last))
      } else if (e.key === ' ' && !(target instanceof HTMLButtonElement)) {
        e.preventDefault()
        setPlaying((p) => !p)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [last])

  const togglePlay = () => {
    if (!playing && index >= last) go(0)
    setPlaying(!playing)
  }

  const about = step?.action && describeAction(step.action)
  const observation = step?.observation?.trim() ?? ''
  const seek = (i: number) => {
    setPlaying(false)
    go(i)
  }

  return (
    <Dialog label="Task replay" className="replay" onClose={onClose}>
      <div className="replay-head">
        <h2 className="truncate" title={title}>
          {title || 'Replay'}
        </h2>
        <button type="button" className="icon-btn" onClick={onClose} aria-label="Close replay">
          <X size={16} />
        </button>
      </div>

      <div className="replay-stage">
        {src && !imgFailed ? (
          <img
            key={src}
            src={src}
            alt={`Screen at step ${index + 1}`}
            draggable={false}
            onError={() => setFailed((prev) => new Set(prev).add(src))}
          />
        ) : (
          <div className="empty">
            {imgFailed
              ? 'This screenshot is no longer available.'
              : "This step didn't use the screen, so there is no picture."}
          </div>
        )}
        {stale && src && !imgFailed && sourceIndex !== null && (
          <span className="replay-stale">Screen from step {sourceIndex + 1}</span>
        )}
      </div>

      <div className="replay-info">
        {step && (
          <>
            <div className="replay-step">
              <strong>{about ? about.verb : 'Wrote the answer'}</strong>
              <span className={`truncate act-detail${about?.mono ? ' mono' : ''}`}>
                {about?.detail}
              </span>
              <span className="tabular">
                Step {index + 1} of {steps.length}
              </span>
            </div>
            {observation && (
              <pre className={`output${step.isError ? ' output-error' : ''}`}>
                {observation.slice(0, 4000)}
              </pre>
            )}
          </>
        )}
      </div>

      <div className="replay-bar">
        <button
          type="button"
          className="icon-btn"
          onClick={() => seek(index - 1)}
          disabled={index <= 0}
          title="Previous step (←)"
          aria-label="Previous step"
        >
          <ChevronLeft size={16} />
        </button>
        <button
          type="button"
          className="icon-btn"
          onClick={togglePlay}
          disabled={steps.length < 2}
          title={playing ? 'Pause (Space)' : 'Play (Space)'}
          aria-label={playing ? 'Pause' : 'Play'}
        >
          {playing ? <Pause size={15} /> : <Play size={15} />}
        </button>
        <button
          type="button"
          className="icon-btn"
          onClick={() => seek(index + 1)}
          disabled={index >= last}
          title="Next step (→)"
          aria-label="Next step"
        >
          <ChevronRight size={16} />
        </button>
        <input
          type="range"
          min={0}
          max={Math.max(0, last)}
          value={index}
          disabled={steps.length < 2}
          onChange={(e) => seek(Number(e.target.value))}
          aria-label="Step"
          aria-valuetext={`Step ${index + 1} of ${steps.length}`}
          style={{ ['--progress' as string]: `${last > 0 ? (index / last) * 100 : 0}%` }}
        />
      </div>
    </Dialog>
  )
}
