import { describe, expect, it } from 'vitest'
import type { TaskUpdate } from '../api'
import type { AgentStep } from '../types'
import {
  applyUpdate,
  buildSegments,
  failTurn,
  isActive,
  needsYou,
  newLiveTurn,
  turnsFromTranscript
} from './turn'

const frame = (u: Partial<TaskUpdate>): TaskUpdate => ({ task_id: 't', status: 'running', ...u })
const step = (n: number, extra: Partial<AgentStep> = {}): AgentStep => ({
  id: String(n),
  stepNumber: n,
  action: { name: 'shell', params: { command: 'ls' } },
  ...extra
})
const ask = frame({ type: 'approval_request', approval: { id: 'a', tool: 'shell', summary: 'rm' } })

describe('applyUpdate', () => {
  it('streams text until the step it belongs to arrives', () => {
    let t = newLiveTurn('q', null)
    t = applyUpdate(t, frame({ type: 'delta', delta: 'Let ' }))
    t = applyUpdate(t, frame({ type: 'delta', delta: 'me' }))
    expect(t.streaming).toBe('Let me')
    t = applyUpdate(t, frame({ type: 'step', step: step(1, { thought: 'Let me' }) }))
    expect(t.streaming).toBe('')
    expect(t.steps).toHaveLength(1)
  })

  it('asks for the user once per request, even when it is replayed', () => {
    let t = applyUpdate({ ...newLiveTurn('q', null), status: 'running' }, ask)
    t = applyUpdate(t, ask)
    expect(t.approvals).toHaveLength(1)
    expect(needsYou(t)).toBe(true)
    t = applyUpdate(
      t,
      frame({ type: 'approval_resolved', approval: { id: 'a', decision: 'approve' } })
    )
    expect(needsYou(t)).toBe(false)
    expect(t.approvals[0].decision).toBe('approve')
  })

  it('expires unanswered requests when the task ends', () => {
    const t = applyUpdate(applyUpdate(newLiveTurn('q', null), ask), {
      ...frame({ type: 'done', error: 'stopped' }),
      status: 'failed'
    })
    expect(t).toMatchObject({ status: 'failed', error: 'stopped' })
    expect(t.approvals[0].decision).toBe('expired')
    expect(isActive(t)).toBe(false)
  })

  it('keeps the last usage when the final frame has none', () => {
    const usage = { total_tokens: 5 } as TaskUpdate['usage']
    let t = applyUpdate(newLiveTurn('q', null), frame({ type: 'usage', usage }))
    t = applyUpdate(t, { ...frame({ type: 'done', usage: null, result: 'ok' }), status: 'done' })
    expect(t).toMatchObject({ usage, result: 'ok', status: 'done' })
  })

  it('records a lost connection', () => {
    expect(failTurn(newLiveTurn('q', null), 'gone')).toMatchObject({
      status: 'failed',
      error: 'gone'
    })
  })
})

describe('turnsFromTranscript', () => {
  it('groups entries by question and leaves an unfinished turn without a result', () => {
    const turns = turnsFromTranscript([
      { type: 'user', content: 'one' },
      { type: 'step', stepNumber: 1, action: null },
      { type: 'result', content: 'done' },
      { type: 'user', content: 'two' }
    ])
    expect(turns).toHaveLength(2)
    expect(turns[0]).toMatchObject({ query: 'one', result: 'done' })
    expect(turns[1]).toMatchObject({ query: 'two', steps: [] })
  })

  it('ignores entries before the first question', () => {
    expect(turnsFromTranscript([{ type: 'result', content: 'x' }])).toEqual([])
  })
})

describe('buildSegments', () => {
  it('groups actions and puts an approval before the action it gates', () => {
    const steps = [step(1), step(2), step(3, { thought: 'Now delete' })]
    const approvals = [{ id: 'a', tool: 'shell', summary: 'rm', stepIndex: 2 }]
    expect(buildSegments(steps, approvals).map((s) => s.kind)).toEqual([
      'actions',
      'thought',
      'approval',
      'actions'
    ])
  })

  it('hides the done tool and approvals that are still waiting for their step', () => {
    const done = step(1, { action: { name: 'done', params: {} } })
    const waiting = [{ id: 'a', tool: 'shell', summary: 'rm', stepIndex: 1 }]
    expect(buildSegments([done], waiting)).toEqual([])
  })
})

describe('messages, plans and attachments', () => {
  it('puts a message before the step that followed it', () => {
    const said = [{ text: 'use the blue one', stepIndex: 1 }]
    const step = (n: number): AgentStep => ({
      id: String(n),
      stepNumber: n,
      action: { name: 'shell', params: { command: 'ls' } }
    })
    const kinds = buildSegments([step(1), step(2)], [], said).map((s) => s.kind)
    expect(kinds).toEqual(['actions', 'message', 'actions'])
  })

  it('keeps the edited plan', () => {
    const base = { task_id: 't', status: 'running' as const }
    let turn = newLiveTurn('q', null, [{ path: '/a/b.png', name: 'b.png' }])
    turn = applyUpdate(turn, {
      ...base,
      type: 'approval_request',
      approval: { id: 'p', tool: 'plan', summary: '1. All' }
    })
    turn = applyUpdate(turn, {
      ...base,
      type: 'approval_resolved',
      approval: { id: 'p', decision: 'approve', text: '1. Some' }
    })
    turn = applyUpdate(turn, { ...base, type: 'message', message: 'hi' })
    expect(turn.approvals[0]).toMatchObject({ summary: '1. Some', decision: 'approve' })
    expect(turn.messages).toEqual([{ text: 'hi', stepIndex: 0 }])
  })

  it('reads them back from a saved chat', () => {
    const [turn] = turnsFromTranscript([
      { type: 'user', content: 'q', task_id: 't1', attachments: ['C:\\x\\a.png'] },
      { type: 'approval', approval: { id: 'p', tool: 'plan', summary: '1.', decision: 'approve' } },
      { type: 'message', content: 'also this' }
    ])
    expect(turn.attachments).toEqual([{ path: 'C:\\x\\a.png', name: 'a.png' }])
    expect(turn).toMatchObject({
      taskId: 't1',
      messages: [{ text: 'also this', stepIndex: 0 }],
      approvals: [{ tool: 'plan', decision: 'approve' }]
    })
  })
})
