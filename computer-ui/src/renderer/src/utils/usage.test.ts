import { describe, expect, it } from 'vitest'
import type { TaskUsage } from '../types'
import {
  BUDGET_OPTIONS,
  budgetFraction,
  formatBudget,
  formatCost,
  formatParams,
  formatPercent,
  formatTokens,
  formatUsd,
  frameForStep,
  isBudgetStop,
  parseBudgetStop,
  parseStoredBudget,
  usageBreakdown,
  usageSummary
} from './usage'

function usage(overrides: Partial<TaskUsage> = {}): TaskUsage {
  return {
    llm_calls: 3,
    input_tokens: 10_000,
    output_tokens: 400,
    cache_read_tokens: 2_000,
    cache_write_tokens: 0,
    total_tokens: 12_400,
    cache_hit_rate: 0.856,
    cost_usd: 0.042,
    ...overrides
  }
}

describe('budget options', () => {
  it('parseStoredBudget accepts only the offered amounts', () => {
    expect(parseStoredBudget('0.25')).toBe(0.25)
    expect(parseStoredBudget('5')).toBe(5)
    expect(parseStoredBudget(null)).toBeNull()
    expect(parseStoredBudget('')).toBeNull()
    expect(parseStoredBudget('3')).toBeNull()
    expect(parseStoredBudget('abc')).toBeNull()
    expect(parseStoredBudget('-1')).toBeNull()
  })

  it('every non-null option round-trips through storage', () => {
    for (const b of BUDGET_OPTIONS) {
      if (b !== null) expect(parseStoredBudget(String(b))).toBe(b)
    }
  })

  it('formatBudget drops cents on whole dollars', () => {
    expect(formatBudget(0.25)).toBe('$0.25')
    expect(formatBudget(0.5)).toBe('$0.50')
    expect(formatBudget(1)).toBe('$1')
    expect(formatBudget(5)).toBe('$5')
  })
})

describe('formatTokens', () => {
  it.each([
    [0, '0'],
    [980, '980'],
    [999.4, '999'],
    [1000, '1K'],
    [12_400, '12.4K'],
    [99_940, '99.9K'],
    [99_960, '100K'],
    [250_000, '250K'],
    [1_000_000, '1M'],
    [3_250_000, '3.3M'],
    [150_000_000, '150M']
  ])('%d → %s', (n, expected) => {
    expect(formatTokens(n)).toBe(expected)
  })

  it('treats negative and non-finite input as 0', () => {
    expect(formatTokens(-5)).toBe('0')
    expect(formatTokens(NaN)).toBe('0')
    expect(formatTokens(Infinity)).toBe('0')
  })
})

describe('formatUsd / formatCost / formatPercent', () => {
  it.each([
    [0, '$0.00'],
    [-1, '$0.00'],
    [NaN, '$0.00'],
    [0.0004, '<$0.001'],
    [0.001, '$0.001'],
    [0.042, '$0.042'],
    [0.1, '$0.10'],
    [0.52, '$0.52'],
    [12.3, '$12.30']
  ])('formatUsd(%d) → %s', (n, expected) => {
    expect(formatUsd(n)).toBe(expected)
  })

  it('formatCost marks estimates and unknown prices', () => {
    expect(formatCost({ cost_usd: 0.042 })).toBe('$0.042')
    expect(formatCost({ cost_usd: 0.042, cost_estimated: true })).toBe('~$0.042')
    expect(formatCost({ cost_usd: null })).toBe('cost n/a')
    expect(formatCost({ cost_usd: null, cost_estimated: true })).toBe('cost n/a')
  })

  it('formatPercent rounds to a whole percent', () => {
    expect(formatPercent(0.856)).toBe('86%')
    expect(formatPercent(0)).toBe('0%')
    expect(formatPercent(1)).toBe('100%')
  })
})

describe('usageSummary', () => {
  it('shows tokens, cache share and cost', () => {
    expect(usageSummary(usage())).toBe('12.4K tokens · 86% from cache · $0.042')
  })

  it('omits the cache share when it is 0 or missing', () => {
    expect(usageSummary(usage({ cache_hit_rate: 0 }))).toBe('12.4K tokens · $0.042')
    expect(usageSummary(usage({ cache_hit_rate: null }))).toBe('12.4K tokens · $0.042')
    expect(usageSummary(usage({ cache_hit_rate: undefined }))).toBe('12.4K tokens · $0.042')
  })

  it('passes through estimated and unknown costs', () => {
    expect(usageSummary(usage({ cache_hit_rate: 0, cost_estimated: true }))).toBe(
      '12.4K tokens · ~$0.042'
    )
    expect(usageSummary(usage({ cache_hit_rate: 0, cost_usd: null }))).toBe(
      '12.4K tokens · cost n/a'
    )
  })
})

describe('budgetFraction', () => {
  it('is spend / budget, clamped to 0..1', () => {
    expect(budgetFraction({ cost_usd: 0.11, budget_usd: 0.25 })).toBeCloseTo(0.44)
    expect(budgetFraction({ cost_usd: 0.6, budget_usd: 0.5 })).toBe(1)
    expect(budgetFraction({ cost_usd: 0, budget_usd: 1 })).toBe(0)
  })

  it('is null without a budget or a known cost', () => {
    expect(budgetFraction({ cost_usd: 0.1, budget_usd: null })).toBeNull()
    expect(budgetFraction({ cost_usd: 0.1, budget_usd: 0 })).toBeNull()
    expect(budgetFraction({ cost_usd: 0.1 })).toBeNull()
    expect(budgetFraction({ cost_usd: null, budget_usd: 1 })).toBeNull()
  })
})

describe('usageBreakdown', () => {
  const labels = (rows: { label: string }[]): string[] => rows.map((r) => r.label)

  it('lists the token counts, calls and cost', () => {
    const rows = usageBreakdown(usage({ input_tokens: 12_345 }))
    expect(labels(rows)).toEqual([
      'Input',
      'Output',
      'Cache read',
      'Cache write',
      'Model calls',
      'Cost'
    ])
    expect(rows[0].value).toBe((12_345).toLocaleString())
    expect(rows[4].value).toBe('3')
    expect(rows[5].value).toBe('$0.042')
  })

  it('adds model and budget rows when known', () => {
    const rows = usageBreakdown(usage({ model: 'claude-x', budget_usd: 0.5 }))
    expect(labels(rows)).toEqual([
      'Input',
      'Output',
      'Cache read',
      'Cache write',
      'Model calls',
      'Model',
      'Cost',
      'Budget'
    ])
    expect(rows.find((r) => r.label === 'Model')?.value).toBe('claude-x')
    expect(rows.find((r) => r.label === 'Budget')?.value).toBe('$0.50')
  })

  it('explains estimated and unknown costs', () => {
    const cost = (u: TaskUsage): string | undefined =>
      usageBreakdown(u).find((r) => r.label === 'Cost')?.value
    expect(cost(usage({ cost_estimated: true }))).toBe('~$0.042 (estimated)')
    expect(cost(usage({ cost_usd: null }))).toBe('n/a (unknown price)')
  })
})

describe('parseBudgetStop / isBudgetStop', () => {
  it('reads budget and spend from the backend message', () => {
    const msg = 'Stopped: this task reached its $0.50 budget (spent $0.52).'
    expect(parseBudgetStop(msg)).toEqual({ budget: 0.5, spent: 0.52 })
    expect(isBudgetStop(msg)).toBe(true)
  })

  it('tolerates a message without amounts', () => {
    expect(parseBudgetStop('Stopped: this task reached its limit.')).toEqual({
      budget: undefined,
      spent: undefined
    })
  })

  it('ignores other errors', () => {
    expect(parseBudgetStop('Something broke (spent $1.00)')).toBeNull()
    expect(parseBudgetStop(undefined)).toBeNull()
    expect(parseBudgetStop(null)).toBeNull()
    expect(parseBudgetStop('')).toBeNull()
    expect(isBudgetStop('Network error')).toBe(false)
    expect(isBudgetStop(undefined)).toBe(false)
  })
})

describe('frameForStep', () => {
  const steps = [{ frame: 'a.jpg' }, { frame: null }, {}, { frame: 'd.jpg' }]

  it("uses the step's own frame", () => {
    expect(frameForStep(steps, 0)).toEqual({ frame: 'a.jpg', sourceIndex: 0, stale: false })
    expect(frameForStep(steps, 3)).toEqual({ frame: 'd.jpg', sourceIndex: 3, stale: false })
  })

  it('falls back to the most recent earlier frame, marked stale', () => {
    expect(frameForStep(steps, 1)).toEqual({ frame: 'a.jpg', sourceIndex: 0, stale: true })
    expect(frameForStep(steps, 2)).toEqual({ frame: 'a.jpg', sourceIndex: 0, stale: true })
  })

  it('clamps an index past the end to the last step', () => {
    expect(frameForStep(steps, 10)).toEqual({ frame: 'd.jpg', sourceIndex: 3, stale: true })
  })

  it('returns no frame when nothing earlier has one', () => {
    const none = { frame: null, sourceIndex: null, stale: false }
    expect(frameForStep([{ frame: null }, { frame: 'b.jpg' }], 0)).toEqual(none)
    expect(frameForStep([], 0)).toEqual(none)
    expect(frameForStep(steps, -1)).toEqual(none)
  })
})

describe('formatParams', () => {
  it('formats strings as-is and other values as JSON', () => {
    expect(formatParams({ action: 'click', x: 10, opts: { double: true } })).toEqual([
      'action: click',
      'x: 10',
      'opts: {"double":true}'
    ])
  })

  it('skips empty values', () => {
    expect(formatParams({ a: null, b: undefined, c: '', d: 0, e: false })).toEqual([
      'd: 0',
      'e: false'
    ])
  })

  it('keeps at most `max` entries', () => {
    expect(formatParams({ a: 1, b: 2, c: 3, d: 4, e: 5 })).toHaveLength(4)
    expect(formatParams({ a: 1, b: 2, c: 3 }, 2)).toEqual(['a: 1', 'b: 2'])
  })

  it('truncates long values to `maxLen` with an ellipsis', () => {
    const [line] = formatParams({ text: 'x'.repeat(100) }, 4, 10)
    expect(line).toBe(`text: ${'x'.repeat(9)}…`)
    expect(formatParams({ text: 'x'.repeat(10) }, 4, 10)).toEqual([`text: ${'x'.repeat(10)}`])
  })

  it('returns [] without params', () => {
    expect(formatParams(undefined)).toEqual([])
    expect(formatParams({})).toEqual([])
  })
})
