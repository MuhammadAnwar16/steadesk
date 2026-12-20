import type { TaskUpdate } from '../api'
import type {
  AgentStep,
  ApprovalItem,
  ApprovalOutcome,
  Attachment,
  TaskStatus,
  TaskUsage,
  Turn,
  TurnMessage
} from '../types'
import { describeAction } from './actionLabels'

/** The task started in this window: a turn that is still changing. */
export interface LiveTurn extends Turn {
  /** Identifies this run before the backend has answered with ids */
  key: string
  taskId: string | null
  sessionId: string | null
  status: TaskStatus
  approvals: ApprovalItem[]
  streaming: string
  startedAt: number
  /** Stop was pressed; the backend winds down at its next check */
  stopping?: boolean
  /** Held before its next action, by you or because you took the mouse */
  paused?: boolean
  pauseReason?: string
}

export const isActive = (turn: Pick<LiveTurn, 'status'> | null | undefined): boolean =>
  turn?.status === 'running' || turn?.status === 'queued'

export const needsYou = (turn: LiveTurn | null | undefined): boolean =>
  !!turn && isActive(turn) && turn.approvals.some((a) => !a.decision)

export function newLiveTurn(
  query: string,
  sessionId: string | null,
  attachments: Attachment[] = []
): LiveTurn {
  return {
    key: crypto.randomUUID(),
    taskId: null,
    sessionId,
    query,
    attachments,
    messages: [],
    steps: [],
    approvals: [],
    streaming: '',
    status: 'queued',
    startedAt: Date.now()
  }
}

/** Anything still pending can no longer be answered. */
const expire = (approvals: ApprovalItem[]): ApprovalItem[] =>
  approvals.map((a) => (a.decision ? a : { ...a, decision: 'expired', submitting: false }))

export function failTurn(turn: LiveTurn, error: string): LiveTurn {
  return {
    ...turn,
    status: 'failed',
    error,
    streaming: '',
    stopping: false,
    paused: false,
    approvals: expire(turn.approvals)
  }
}

/** Folds one WebSocket frame into the turn. */
export function applyUpdate(turn: LiveTurn, update: TaskUpdate): LiveTurn {
  let next = turn
  if (update.usage) next = { ...next, usage: update.usage }
  if (update.type === 'delta' && update.delta) {
    next = { ...next, streaming: next.streaming + update.delta }
  }

  if (update.type === 'paused') {
    next = { ...next, paused: !!update.paused, pauseReason: update.reason ?? undefined }
  }

  if (update.type === 'message' && update.message) {
    const said = { text: update.message, stepIndex: next.steps.length }
    next = { ...next, messages: [...(next.messages ?? []), said] }
  }

  const approval = update.approval
  if (update.type === 'approval_request' && approval) {
    // Pending requests are replayed on connect, so ignore ones we have.
    if (!next.approvals.some((a) => a.id === approval.id)) {
      const item: ApprovalItem = {
        id: approval.id,
        tool: approval.tool ?? 'tool',
        summary: approval.summary ?? '',
        args: approval.args,
        reason: approval.reason,
        tier: approval.tier,
        can_always: approval.can_always,
        changes: approval.changes,
        stepIndex: next.steps.length
      }
      next = { ...next, approvals: [...next.approvals, item] }
    }
  }
  if (update.type === 'approval_resolved' && approval) {
    next = patchApproval(next, approval.id, (a) => ({
      ...a,
      summary: approval.text ?? a.summary,
      decision: approval.decision ?? 'expired',
      submitting: false,
      submitError: undefined
    }))
  }

  if (update.step) next = { ...next, steps: [...next.steps, update.step], streaming: '' }

  if (update.status === 'done' || update.status === 'failed') {
    next = {
      ...next,
      status: update.status,
      streaming: '',
      stopping: false,
      paused: false,
      approvals: expire(next.approvals),
      result: update.result || next.result,
      error: update.error || next.error
    }
  }
  return next
}

export function patchApproval(
  turn: LiveTurn,
  id: string,
  fn: (a: ApprovalItem) => ApprovalItem
): LiveTurn {
  return { ...turn, approvals: turn.approvals.map((a) => (a.id === id ? fn(a) : a)) }
}

/** Rebuilds a chat's turns from its saved transcript. */
export function turnsFromTranscript(transcript: unknown[]): Turn[] {
  const turns: Turn[] = []
  for (const raw of transcript) {
    const entry = raw as Record<string, unknown>
    if (entry.type === 'user') {
      const paths = Array.isArray(entry.attachments) ? entry.attachments.map(String) : []
      turns.push({
        query: String(entry.content ?? ''),
        taskId: typeof entry.task_id === 'string' ? entry.task_id : null,
        attachments: paths.map((path) => ({ path, name: path.split(/[\\/]/).pop() || path })),
        messages: [],
        approvals: [],
        steps: []
      })
      continue
    }
    const turn = turns.at(-1)
    if (!turn) continue
    if (entry.type === 'step') {
      turn.steps.push({
        id: String(entry.stepNumber ?? turn.steps.length + 1),
        stepNumber: entry.stepNumber as number,
        thought: entry.thought as string | undefined,
        action: entry.action as AgentStep['action'],
        observation: entry.observation as string | undefined,
        isError: entry.isError as boolean | undefined,
        frame: typeof entry.frame === 'string' ? entry.frame : null
      })
    } else if (entry.type === 'message') {
      turn.messages!.push({ text: String(entry.content ?? ''), stepIndex: turn.steps.length })
    } else if (entry.type === 'approval') {
      const a = entry.approval as { id: string; tool: string; summary: string; decision: string }
      turn.approvals!.push({
        id: a.id,
        tool: a.tool,
        summary: a.summary,
        decision: a.decision as ApprovalOutcome,
        stepIndex: turn.steps.length
      })
    } else if (entry.type === 'result' || entry.type === 'error') {
      if (entry.type === 'result') turn.result = entry.content as string
      else turn.error = (entry.content as string) || 'Something went wrong.'
      turn.usage = (entry.usage as TaskUsage | null | undefined) ?? null
    }
  }
  return turns
}

export type Segment =
  | { kind: 'thought'; key: string; text: string }
  | { kind: 'actions'; key: string; items: { step: AgentStep; index: number }[] }
  | { kind: 'approval'; key: string; approval: ApprovalItem }
  | { kind: 'message'; key: string; text: string }

/**
 * Orders a turn for display. An approval with stepIndex i gates step i, so it
 * goes after that step's thought and before its action. Approvals for a step
 * that hasn't arrived yet are left out: they belong after any streaming text.
 * Messages follow the same rule; they come first, as they were read before the step.
 */
export function buildSegments(
  steps: AgentStep[],
  approvals: ApprovalItem[] = [],
  messages: TurnMessage[] = []
): Segment[] {
  const out: Segment[] = []
  const plan = steps.length ? approvals.find((a) => a.tool === 'plan' && a.stepIndex === 0) : null
  if (plan) out.push({ kind: 'approval', key: `p${plan.id}`, approval: plan })
  steps.forEach((step, index) => {
    messages.forEach((m, i) => {
      if (m.stepIndex === index) out.push({ kind: 'message', key: `m${i}`, text: m.text })
    })
    if (step.thought) out.push({ kind: 'thought', key: `t${index}`, text: step.thought })
    for (const approval of approvals) {
      if (approval.stepIndex === index && approval !== plan)
        out.push({ kind: 'approval', key: `p${approval.id}`, approval })
    }
    if (!step.action || !describeAction(step.action)) return
    const last = out.at(-1)
    if (last?.kind === 'actions') last.items.push({ step, index })
    else out.push({ kind: 'actions', key: `a${index}`, items: [{ step, index }] })
  })
  return out
}
