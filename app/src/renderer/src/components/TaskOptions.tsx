import { ChevronDown, CircleDollarSign, Hand, ListChecks, ShieldCheck } from 'lucide-react'
import type { ModelOption } from '../api'
import { BUDGET_OPTIONS, formatBudget } from '../utils/usage'
import Menu from './Menu'

/** 'auto' holds for one task only */
export type ApprovalMode = 'ask' | 'plan' | 'auto'

const MODES = {
  ask: {
    label: 'Ask first',
    hint: 'You approve changes such as moving files, installing or sending.',
    icon: Hand
  },
  plan: {
    label: 'Plan first',
    hint: 'You check and edit a plan before it starts, and still approve changes.',
    icon: ListChecks
  },
  auto: {
    label: 'Work without asking',
    hint: 'For the next task only. Steadesk still asks before deleting, sending, paying or reading secrets.',
    icon: ShieldCheck
  }
}

interface Props {
  models: ModelOption[]
  model?: string
  onModel: (id: string) => void
  mode: ApprovalMode
  onMode: (mode: ApprovalMode) => void
  budget: number | null
  onBudget: (budget: number | null) => void
}

/** Composer toolbar: which model, whether to ask first, and the spending limit for the next task. */
export default function TaskOptions(props: Props) {
  const { models, model, onModel, mode, onMode, budget, onBudget } = props
  const ModeIcon = MODES[mode].icon
  const selected = models.find((m) => m.id === model) ?? models[0]
  return (
    <>
      {selected && (
        <Menu
          label="Model"
          heading
          items={models.map((m) => ({
            label: m.label,
            checked: m.id === selected.id,
            onSelect: () => onModel(m.id)
          }))}
          trigger={(p) => (
            <button type="button" className="picker" title="Model" {...p}>
              <span className="truncate">{selected.label}</span>
              <ChevronDown size={12} />
            </button>
          )}
        />
      )}
      <Menu
        label="Before making changes"
        heading
        items={(Object.keys(MODES) as ApprovalMode[]).map((id) => ({
          ...MODES[id],
          checked: id === mode,
          onSelect: () => onMode(id)
        }))}
        trigger={(p) => (
          <button
            type="button"
            className={`picker${mode === 'auto' ? ' picker-on' : ''}`}
            title="Before making changes"
            {...p}
          >
            <ModeIcon size={13} />
            <span>{mode === 'auto' ? 'Without asking' : MODES[mode].label}</span>
            <ChevronDown size={12} />
          </button>
        )}
      />
      <Menu
        label="Spending limit per task"
        heading
        items={BUDGET_OPTIONS.map((b) => ({
          label: b ? formatBudget(b) : 'No limit',
          checked: b === budget,
          onSelect: () => onBudget(b)
        }))}
        trigger={(p) => (
          <button type="button" className="picker" title="Spending limit per task" {...p}>
            <CircleDollarSign size={13} />
            <span>{budget ? `${formatBudget(budget)} limit` : 'No limit'}</span>
            <ChevronDown size={12} />
          </button>
        )}
      />
    </>
  )
}
