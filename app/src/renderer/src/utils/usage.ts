import type { AgentStep, TaskUsage } from '../types'

// ── Budget ──────────────────────────────────────────────

export const BUDGET_STORAGE_KEY = 'steadesk-budget'

/** Composer budget choices; null = no limit. */
export const BUDGET_OPTIONS: (number | null)[] = [null, 0.25, 0.5, 1, 2, 5]

/** Stored budget (dollars) or null; anything not in BUDGET_OPTIONS counts as no limit. */
export function parseStoredBudget(raw: string | null): number | null {
  if (!raw) return null
  const n = Number(raw)
  return BUDGET_OPTIONS.includes(n) ? n : null
}

/** "$0.25", "$1", "$5" — budget labels. */
export function formatBudget(budget: number): string {
  return Number.isInteger(budget) ? `$${budget}` : `$${budget.toFixed(2)}`
}

// ── Numbers ─────────────────────────────────────────────

/** 980 → "980", 12_400 → "12.4K", 3_250_000 → "3.3M". */
export function formatTokens(n: number): string {
  if (!Number.isFinite(n) || n < 0) return '0'
  if (n < 1000) return String(Math.round(n))
  if (n < 1_000_000) {
    const k = n / 1000
    return `${k < 99.95 ? k.toFixed(1).replace(/\.0$/, '') : Math.round(k)}K`
  }
  const m = n / 1_000_000
  return `${m < 99.95 ? m.toFixed(1).replace(/\.0$/, '') : Math.round(m)}M`
}

/** Dollars: 0 → "$0.00", 0.0004 → "<$0.001", 0.042 → "$0.042", 0.52 → "$0.52", 12.3 → "$12.30". */
export function formatUsd(n: number): string {
  if (!Number.isFinite(n) || n <= 0) return '$0.00'
  if (n < 0.001) return '<$0.001'
  if (n < 0.1) return `$${n.toFixed(3)}`
  return `$${n.toFixed(2)}`
}

/** Task cost for display: "~" prefix when estimated, "cost n/a" when the price is unknown. */
export function formatCost(usage: Pick<TaskUsage, 'cost_usd' | 'cost_estimated'>): string {
  if (usage.cost_usd === null || usage.cost_usd === undefined) return 'cost n/a'
  return `${usage.cost_estimated ? '~' : ''}${formatUsd(usage.cost_usd)}`
}

/** 0.856 → "86%". */
export function formatPercent(rate: number): string {
  return `${Math.round(rate * 100)}%`
}

/** One-line summary, e.g. "12.4K tokens · 86% from cache · $0.042". */
export function usageSummary(usage: TaskUsage): string {
  const parts = [`${formatTokens(usage.total_tokens)} tokens`]
  if (usage.cache_hit_rate && usage.cache_hit_rate > 0)
    parts.push(`${formatPercent(usage.cache_hit_rate)} from cache`)
  parts.push(formatCost(usage))
  return parts.join(' · ')
}

/** Share of the budget spent (0..1, clamped), or null when there is no budget or cost. */
export function budgetFraction(usage: Pick<TaskUsage, 'cost_usd' | 'budget_usd'>): number | null {
  const { cost_usd, budget_usd } = usage
  if (!budget_usd || budget_usd <= 0 || cost_usd === null || cost_usd === undefined) return null
  return Math.min(1, Math.max(0, cost_usd / budget_usd))
}

/** Rows for the breakdown popover. */
export function usageBreakdown(usage: TaskUsage): { label: string; value: string }[] {
  const rows = [
    { label: 'Input', value: usage.input_tokens.toLocaleString() },
    { label: 'Output', value: usage.output_tokens.toLocaleString() },
    { label: 'Cache read', value: usage.cache_read_tokens.toLocaleString() },
    { label: 'Cache write', value: usage.cache_write_tokens.toLocaleString() },
    { label: 'Model calls', value: String(usage.llm_calls) }
  ]
  if (usage.model) rows.push({ label: 'Model', value: usage.model })
  rows.push({
    label: 'Cost',
    value:
      usage.cost_usd === null || usage.cost_usd === undefined
        ? 'n/a (unknown price)'
        : `${formatCost(usage)}${usage.cost_estimated ? ' (estimated)' : ''}`
  })
  if (usage.budget_usd) rows.push({ label: 'Budget', value: formatBudget(usage.budget_usd) })
  return rows
}

// ── Budget stop ─────────────────────────────────────────

const BUDGET_STOP_PREFIX = 'Stopped: this task reached its'

/**
 * Parse the backend's budget-stop error ("Stopped: this task reached its
 * $0.50 budget (spent $0.52)."). Returns null for any other error.
 */
export function parseBudgetStop(
  error: string | undefined | null
): { budget?: number; spent?: number } | null {
  if (!error || !error.startsWith(BUDGET_STOP_PREFIX)) return null
  const budget = error.match(/its \$([\d.]+) budget/)
  const spent = error.match(/spent \$([\d.]+)/)
  return {
    budget: budget ? Number(budget[1]) : undefined,
    spent: spent ? Number(spent[1]) : undefined
  }
}

/** True when this error is the backend's budget stop. */
export const isBudgetStop = (error?: string | null): boolean => parseBudgetStop(error) !== null

// ── Replay ──────────────────────────────────────────────

/**
 * The frame to show for step `index`: its own frame, else the most recent
 * earlier one (`stale`), else none.
 */
export function frameForStep(
  steps: Pick<AgentStep, 'frame'>[],
  index: number
): { frame: string | null; sourceIndex: number | null; stale: boolean } {
  for (let i = Math.min(index, steps.length - 1); i >= 0; i--) {
    const f = steps[i]?.frame
    if (f) return { frame: f, sourceIndex: i, stale: i !== index }
  }
  return { frame: null, sourceIndex: null, stale: false }
}

/** Short "key: value" list of an action's params for the replay header. */
export function formatParams(
  params: Record<string, unknown> | undefined,
  max = 4,
  maxLen = 80
): string[] {
  if (!params) return []
  const out: string[] = []
  for (const [k, v] of Object.entries(params)) {
    if (v === null || v === undefined || v === '') continue
    let text = typeof v === 'string' ? v : JSON.stringify(v)
    if (text.length > maxLen) text = `${text.slice(0, maxLen - 1)}…`
    out.push(`${k}: ${text}`)
    if (out.length >= max) break
  }
  return out
}
