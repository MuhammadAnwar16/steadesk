import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { ArrowDown, Bookmark, ChevronRight, CircleAlert, CircleStop, Paperclip } from 'lucide-react'
import type { ApprovalDecision, ApprovalItem, Turn } from '../types'
import { buildSegments, isActive, needsYou, type LiveTurn } from '../utils/turn'
import { describeAction } from '../utils/actionLabels'
import { isBudgetStop } from '../utils/usage'
import Activity from './Activity'
import ApprovalCard from './ApprovalCard'
import CopyButton from './CopyButton'
import Prose from './Prose'
import TurnChanges from './TurnChanges'
import { BudgetStopNotice, TurnFooter } from './UsageDisplay'

interface Props {
  turns: Turn[]
  live: LiveTurn | null
  sessionId: string | null
  onRespond: (id: string, decision: ApprovalDecision, text?: string) => void
  /** `turnIndex` counts the live turn as the last one */
  onOpenReplay: (turnIndex: number, stepIndex: number) => void
  onRetry: (query: string) => void
  /** Keep a question as a saved task */
  onSaveTask: (query: string) => void
}

/** How close to the end still counts as reading the latest. */
const NEAR_END = 80

function Working({ live }: { live: LiveTurn }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [])
  const seconds = Math.max(0, Math.floor((now - live.startedAt) / 1000))
  const time = seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`
  const label = live.stopping ? 'Stopping' : live.status === 'queued' ? 'Starting' : 'Working'
  return (
    <div className="working">
      <span className="lamp lamp-working" aria-hidden />
      <span role="status">{label}…</span>
      {seconds >= 3 && <span className="tabular">{time}</span>}
    </div>
  )
}

function Problem({ turn, onRetry }: { turn: Turn & { error: string }; onRetry?: () => void }) {
  if (isBudgetStop(turn.error)) return <BudgetStopNotice error={turn.error} usage={turn.usage} />
  const stopped = turn.error === 'stopped'
  return (
    <div className={`notice${stopped ? '' : ' notice-error'}`} role={stopped ? 'status' : 'alert'}>
      {stopped ? <CircleStop size={15} /> : <CircleAlert size={15} />}
      <div>
        <strong>{stopped ? 'You stopped this task' : "This task didn't finish"}</strong>
        <p>
          {stopped
            ? turn.steps.length > 0
              ? 'What it had already done is listed above.'
              : 'It had not done anything yet.'
            : turn.error}
        </p>
        {onRetry && (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            style={{ marginTop: 8 }}
            onClick={onRetry}
          >
            Edit and try again
          </button>
        )}
      </div>
    </div>
  )
}

interface TurnProps {
  turn: Turn | LiveTurn
  last: boolean
  sessionId: string | null
  onRespond?: (id: string, decision: ApprovalDecision, text?: string) => void
  onOpenReplay: (stepIndex: number) => void
  onRetry: (query: string) => void
  onSaveTask: (query: string) => void
}

function Said({ text }: { text: string }) {
  return (
    <div className="ask">
      <div className="ask-text">{text}</div>
    </div>
  )
}

function TurnView(props: TurnProps) {
  const { turn, last, sessionId, onRespond, onOpenReplay, onRetry, onSaveTask } = props
  const live = 'key' in turn ? turn : null
  const running = isActive(live)
  // Steps stay open for the task you watched, and for one that has no answer to show.
  const [open, setOpen] = useState(!!live || !turn.result)
  const [openPlan, setOpenPlan] = useState<string | null>(null)
  const segments = useMemo(
    () => buildSegments(turn.steps, turn.approvals, turn.messages),
    [turn.steps, turn.approvals, turn.messages]
  )
  const actions = turn.steps.filter((s) => s.action && describeAction(s.action)).length
  const waiting = turn.approvals?.filter((a) => a.stepIndex >= turn.steps.length) ?? []
  const unread = turn.messages?.filter((m) => m.stepIndex >= turn.steps.length) ?? []
  const interrupted = !running && !turn.result && !turn.error
  const approvalCard = (key: string, approval: ApprovalItem): React.JSX.Element => (
    <ApprovalCard
      key={key}
      approval={approval}
      onRespond={onRespond}
      planOpen={openPlan === approval.id}
      onPlanToggle={() => setOpenPlan((id) => (id === approval.id ? null : approval.id))}
    />
  )

  return (
    <article className="turn">
      <div className="ask">
        <button
          type="button"
          className="icon-btn"
          title="Save as a task to run again"
          aria-label="Save as a task to run again"
          onClick={() => onSaveTask(turn.query)}
        >
          <Bookmark size={14} />
        </button>
        <CopyButton text={turn.query} />
        <div className="ask-text">
          {turn.query}
          {!!turn.attachments?.length && (
            <ul className="ask-files" aria-label="Attached files">
              {turn.attachments.map((a) => (
                <li key={a.path} title={a.path}>
                  <Paperclip size={12} aria-hidden />
                  <span className="truncate">{a.name}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {!running && actions > 0 && (
        <button
          type="button"
          className="steps-toggle"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          <ChevronRight size={14} className="chevron" aria-hidden />
          {actions === 1 ? '1 step' : `${actions} steps`}
        </button>
      )}

      {(open || running) && segments.length > 0 && (
        <div className="steps">
          {segments.map((s) =>
            s.kind === 'thought' ? (
              <Prose key={s.key} text={s.text} note />
            ) : s.kind === 'message' ? (
              <Said key={s.key} text={s.text} />
            ) : s.kind === 'approval' ? (
              approvalCard(s.key, s.approval)
            ) : (
              <Activity
                key={s.key}
                items={s.items}
                sessionId={sessionId}
                onOpenReplay={onOpenReplay}
              />
            )
          )}
        </div>
      )}

      {live?.streaming && <Prose text={live.streaming} note />}
      {unread.map((m, i) => (
        <Said key={i} text={m.text} />
      ))}
      {waiting.map((a) => approvalCard(a.id, a))}
      {live && running && !live.streaming && !live.paused && !needsYou(live) && (
        <Working live={live} />
      )}

      {turn.result && <Prose text={turn.result} />}
      {turn.error && (
        <Problem
          turn={{ ...turn, error: turn.error }}
          onRetry={last ? () => onRetry(turn.query) : undefined}
        />
      )}
      {interrupted && (
        <div className="notice" role="status">
          <CircleStop size={15} />
          <div>
            <strong>This task has no result</strong>
            <p>Steadesk was probably closed while it was running.</p>
          </div>
        </div>
      )}
      {!running && sessionId && turn.taskId && (
        <TurnChanges sessionId={sessionId} taskId={turn.taskId} />
      )}
      {!running && (
        <TurnFooter
          usage={turn.usage}
          answer={turn.result}
          onReplay={turn.steps.length > 0 ? () => onOpenReplay(0) : undefined}
        />
      )}
    </article>
  )
}

/** The conversation. Follows new content only while you are reading the end of it. */
export default function Feed(props: Props) {
  const { turns, live, sessionId, onRespond, onOpenReplay, onRetry, onSaveTask } = props
  const scroller = useRef<HTMLDivElement>(null)
  const following = useRef(true)
  const [behind, setBehind] = useState(false)
  const all: (Turn | LiveTurn)[] = live ? [...turns, live] : turns

  const toEnd = (): void => {
    const el = scroller.current
    if (el) el.scrollTop = el.scrollHeight
  }

  // A new question always goes to the end, wherever you were
  useLayoutEffect(() => {
    following.current = true
    toEnd()
  }, [live?.key])

  useLayoutEffect(() => {
    if (following.current) toEnd()
  }, [turns, live])

  // The panel below grows and shrinks (live view, longer message)
  useEffect(() => {
    const el = scroller.current
    if (!el) return
    const observer = new ResizeObserver(() => {
      if (following.current) toEnd()
    })
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  const onScroll = (): void => {
    const el = scroller.current
    if (!el) return
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < NEAR_END
    following.current = near
    setBehind(!near)
  }

  return (
    <div className="feed-wrap">
      <div ref={scroller} className="feed" onScroll={onScroll}>
        <div className="column">
          {all.map((turn, i) => (
            <TurnView
              key={'key' in turn ? turn.key : i}
              turn={turn}
              last={i === all.length - 1}
              sessionId={sessionId}
              onRespond={turn === live ? onRespond : undefined}
              onOpenReplay={(step) => onOpenReplay(i, step)}
              onRetry={onRetry}
              onSaveTask={onSaveTask}
            />
          ))}
        </div>
      </div>
      {behind && (
        <button
          type="button"
          className="btn btn-secondary to-latest"
          onClick={() => {
            following.current = true
            toEnd()
          }}
        >
          {needsYou(live) ? (
            <>
              <span className="lamp lamp-waiting" aria-hidden />
              Steadesk needs you
            </>
          ) : (
            <>
              <ArrowDown size={13} />
              Jump to latest
            </>
          )}
        </button>
      )}
    </div>
  )
}
