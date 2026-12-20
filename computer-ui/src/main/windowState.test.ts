import { describe, expect, it, vi } from 'vitest'

vi.mock('electron', () => ({ app: {}, screen: {} }))
const { validState } = await import('./windowState')

const screenA = { x: 0, y: 0, width: 1440, height: 900 }
const saved = { bounds: { x: 100, y: 60, width: 1000, height: 700 }, maximized: true }

describe('validState', () => {
  it('keeps a saved position that is on a screen', () => {
    expect(validState(saved, [screenA])).toEqual(saved)
  })
  it('ignores a position on a display that is gone', () => {
    const away = { ...saved, bounds: { ...saved.bounds, x: 2000 } }
    expect(validState(away, [screenA]).bounds).toEqual({ width: 1180, height: 780 })
    expect(validState(away, [screenA, { ...screenA, x: 1440 }])).toEqual(away)
  })
  it('ignores damaged files', () => {
    for (const bad of [null, {}, { bounds: { x: 'a' } }, 5])
      expect(validState(bad, [screenA]).bounds.width).toBe(1180)
  })
})
