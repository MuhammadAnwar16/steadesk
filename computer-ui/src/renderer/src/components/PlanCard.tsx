import { useState } from 'react'
import type { ApprovalDecision, ApprovalItem } from '../types'

interface Props {
  approval: ApprovalItem
  onRespond?: (id: string, decision: ApprovalDecision, text?: string) => void
}

/** The plan Steadesk wrote, to change or turn down before anything happens. */
export default function PlanCard({ approval, onRespond }: Props) {
  const [text, setText] = useState(approval.summary)
  const ready = !approval.submitting && !!onRespond
  return (
    <div className="approval" role="group" aria-label="Check the plan">
      <div className="approval-title">
        <span className="lamp lamp-waiting" aria-hidden />
        Check the plan
      </div>
      <textarea
        className="plan-text"
        aria-label="Plan"
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <p className="approval-reason">
        You can change it. Steadesk still asks before it changes, sends or deletes anything.
      </p>
      <div className="row">
        <button
          type="button"
          className="btn btn-primary"
          disabled={!ready || !text.trim()}
          onClick={() => onRespond?.(approval.id, 'approve', text.trim())}
        >
          Start
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={!ready}
          onClick={() => onRespond?.(approval.id, 'deny')}
        >
          Don’t do this
        </button>
      </div>
      {approval.submitError && (
        <p className="form-error" role="alert">
          {approval.submitError}
        </p>
      )}
    </div>
  )
}
