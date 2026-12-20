import { useEffect, useState } from 'react'
import { Check, ChevronRight, Clock, X } from 'lucide-react'
import type { ApprovalDecision, ApprovalItem } from '../types'
import { keysFor } from '../utils/platform'
import ChangePreview from './ChangePreview'
import PlanCard from './PlanCard'
import Prose from './Prose'

interface Props {
  approval: ApprovalItem
  /** Omitted for read-only cards (earlier turns) */
  onRespond?: (id: string, decision: ApprovalDecision, text?: string) => void
  /** Whether an answered plan is open. The feed keeps it: the card is recreated when a step arrives. */
  planOpen?: boolean
  onPlanToggle?: () => void
}

/** A click meant for something else must not approve a card that just appeared under it. */
const ARM_MS = 600

const TITLES: Record<string, string> = {
  shell: 'Steadesk wants to run a command',
  desktop: 'Steadesk wants to act on your screen',
  browser: 'Steadesk wants to act on a web page',
  excel: 'Steadesk wants to save a workbook',
  files: 'Steadesk wants to change your files'
}

const OUTCOME = {
  approve: { label: 'Approved:', icon: Check },
  always: { label: 'Approved for this chat:', icon: Check },
  deny: { label: 'Denied:', icon: X },
  expired: { label: 'Not answered:', icon: Clock }
}

/** One quiet line once a request is answered. */
function Resolved({ approval, planOpen, onPlanToggle }: Props) {
  const { label, icon: Icon } = OUTCOME[approval.decision ?? 'expired']
  if (approval.tool === 'plan') {
    const agreed = approval.decision === 'approve'
    return (
      <details className="plan-done" open={planOpen}>
        <summary
          onClick={(e) => {
            e.preventDefault()
            onPlanToggle?.()
          }}
        >
          <ChevronRight size={14} className="chevron" aria-hidden />
          {agreed ? 'The plan you approved' : 'The plan (not approved)'}
        </summary>
        <Prose text={approval.summary} note />
      </details>
    )
  }
  return (
    <div className="approval-done" title={approval.summary}>
      <Icon size={13} />
      <span>{label}</span>
      <span className="mono truncate">
        {approval.summary.replace(/\s+/g, ' ') || approval.tool}
      </span>
    </div>
  )
}

function Pending({ approval, onRespond }: Props) {
  const [armed, setArmed] = useState(false)
  const ready = armed && !approval.submitting && !!onRespond
  const { id, tool } = approval

  useEffect(() => {
    const timer = setTimeout(() => setArmed(true), ARM_MS)
    return () => clearTimeout(timer)
  }, [])

  // ⌘↩ approves, except while typing: there it would be meant for the message.
  useEffect(() => {
    if (!ready) return
    const onKey = (e: KeyboardEvent): void => {
      if (e.key !== 'Enter' || !(e.metaKey || e.ctrlKey) || e.repeat) return
      const el = document.activeElement
      const typing = el instanceof HTMLTextAreaElement || el instanceof HTMLInputElement
      if (typing && el.value) return
      if (document.querySelector('dialog[open]')) return
      e.preventDefault()
      onRespond?.(id, 'approve')
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [ready, id, onRespond])

  const title = TITLES[tool] ?? `Steadesk wants to use ${tool.split('__')[0]}`

  return (
    <div className="approval" role="group" aria-label={title}>
      <div className="approval-title">
        <span className="lamp lamp-waiting" aria-hidden />
        {title}
      </div>
      {approval.summary && <pre tabIndex={0}>{approval.summary}</pre>}
      {approval.changes?.some((c, _, all) => all.length > 1 || c.note || c.after !== undefined) && (
        <ChangePreview changes={approval.changes} />
      )}
      {approval.reason && <p className="approval-reason">{approval.reason}</p>}
      <div className="row">
        <button
          type="button"
          className="btn btn-primary"
          disabled={!ready}
          onClick={() => onRespond?.(id, 'approve')}
        >
          Approve
          <kbd aria-hidden>{keysFor('mod+enter').join(' ')}</kbd>
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={!ready}
          onClick={() => onRespond?.(id, 'deny')}
        >
          Deny
        </button>
        {approval.can_always !== false && (
          <button
            type="button"
            className="btn btn-quiet"
            disabled={!ready}
            onClick={() => onRespond?.(id, 'always')}
          >
            Always allow in this chat
          </button>
        )}
      </div>
      {approval.submitError && (
        <p className="form-error" role="alert">
          {approval.submitError}
        </p>
      )}
    </div>
  )
}

/** Request for the user to allow an action. The agent waits while it is pending. */
export default function ApprovalCard(props: Props) {
  const { approval } = props
  if (approval.decision) return <Resolved {...props} />
  return approval.tool === 'plan' ? (
    <PlanCard key={approval.id} {...props} />
  ) : (
    <Pending key={props.approval.id} {...props} />
  )
}
