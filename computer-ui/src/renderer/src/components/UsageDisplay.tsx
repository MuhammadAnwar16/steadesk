import { CircleDollarSign, Play } from 'lucide-react'
import type { TaskUsage } from '../types'
import {
  budgetFraction,
  formatBudget,
  formatCost,
  formatTokens,
  parseBudgetStop,
  usageBreakdown,
  usageSummary
} from '../utils/usage'
import CopyButton from './CopyButton'
import Menu from './Menu'

/** Live usage in the composer while a task runs, with a bar toward the budget when one is set. */
export function UsageMeter({ usage, budget }: { usage?: TaskUsage | null; budget: number | null }) {
  const limit = usage?.budget_usd ?? budget
  const cost = usage ? formatCost(usage) : '$0.00'
  const fraction = usage ? budgetFraction({ cost_usd: usage.cost_usd, budget_usd: limit }) : 0
  return (
    <div className="meter tabular">
      <span>
        {usage ? formatTokens(usage.total_tokens) : '0'} tokens ·{' '}
        {limit ? `${cost} of ${formatBudget(limit)}` : cost}
      </span>
      {limit && fraction !== null && (
        <span className="meter-track" aria-hidden>
          <span
            className={`meter-fill${fraction >= 0.85 ? ' meter-near' : ''}`}
            style={{ width: `${Math.max(2, fraction * 100)}%` }}
          />
        </span>
      )}
    </div>
  )
}

interface FooterProps {
  usage?: TaskUsage | null
  /** The answer, for the copy button */
  answer?: string
  onReplay?: () => void
}

/** Under a finished task: copy the answer, replay it, and what it cost (click for the breakdown). */
export function TurnFooter({ usage, answer, onReplay }: FooterProps) {
  if (!usage && !answer && !onReplay) return null
  return (
    <div className="turn-footer">
      {answer && <CopyButton text={answer} label="Copy answer" />}
      {onReplay && (
        <button
          type="button"
          className="btn btn-quiet"
          onClick={onReplay}
          title="Step through what Steadesk did"
        >
          <Play size={12} />
          Replay
        </button>
      )}
      {usage && (
        <Menu
          label="Usage"
          heading
          trigger={(props) => (
            <button
              type="button"
              className="btn btn-quiet tabular turn-footer-usage"
              title="Show usage"
              {...props}
            >
              {usageSummary(usage)}
            </button>
          )}
        >
          <dl className="breakdown tabular">
            {usageBreakdown(usage).map((row) => (
              <div key={row.label} style={{ display: 'contents' }}>
                <dt>{row.label}</dt>
                <dd>{row.value}</dd>
              </div>
            ))}
          </dl>
        </Menu>
      )}
    </div>
  )
}

/** Shown instead of an error when a task reached its budget. */
export function BudgetStopNotice({ error, usage }: { error: string; usage?: TaskUsage | null }) {
  const parsed = parseBudgetStop(error)
  const budget = parsed?.budget ?? usage?.budget_usd ?? undefined
  const spent = parsed?.spent ?? usage?.cost_usd ?? undefined
  return (
    <div className="notice" role="status">
      <CircleDollarSign size={15} />
      <div>
        <strong>
          {budget !== undefined
            ? `Stopped at your ${formatBudget(budget)} budget`
            : 'Stopped at your budget'}
        </strong>
        <p>
          {spent !== undefined &&
            `It spent ${formatCost({ cost_usd: spent, cost_estimated: usage?.cost_estimated })}. `}
          Raise the limit below and ask again to let it continue.
        </p>
      </div>
    </div>
  )
}
