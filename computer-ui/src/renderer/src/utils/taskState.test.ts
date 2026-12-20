import { describe, expect, it } from 'vitest'
import { taskState } from './taskState'
import { applyUpdate, newLiveTurn } from './turn'

const running = { ...newLiveTurn('Tidy up', null), status: 'running' as const }
const frame = { task_id: 't', status: 'running' as const }

describe('taskState', () => {
  it('is idle without a task or after it ended', () => {
    expect(taskState(null).phase).toBe('idle')
    expect(taskState(applyUpdate(running, { ...frame, status: 'done' })).phase).toBe('idle')
  })

  it('shows the latest step', () => {
    const step = {
      id: '1',
      stepNumber: 1,
      action: { name: 'desktop', params: { action: 'click', target: 'Downloads' } }
    }
    expect(taskState(applyUpdate(running, { ...frame, step })).detail).toBe('Clicked Downloads')
  })

  it('says why it paused, and that an approval comes first', () => {
    const paused = applyUpdate(running, {
      ...frame,
      type: 'paused',
      paused: true,
      reason: 'You moved the mouse'
    })
    expect(taskState(paused)).toMatchObject({ phase: 'paused', detail: 'You moved the mouse' })
    const asked = applyUpdate(paused, {
      ...frame,
      type: 'approval_request',
      approval: { id: 'a', tool: 'desktop', summary: 'Click “Send”', reason: 'Sends something' }
    })
    expect(taskState(asked)).toMatchObject({ phase: 'waiting', detail: 'Sends something' })
    expect(applyUpdate(paused, { ...frame, type: 'paused', paused: false }).paused).toBe(false)
  })
})
