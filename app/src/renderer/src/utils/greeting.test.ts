import { afterEach, describe, expect, it, vi } from 'vitest'
import { getGreeting } from './greeting'

function greet(hour: number, userName = 'Ada'): string {
  vi.stubGlobal('window', { windowAPI: { userName } })
  return getGreeting(new Date(2026, 11, 9, hour, 30))
}

afterEach(() => vi.unstubAllGlobals())

describe('getGreeting', () => {
  it('greets by time of day with the user name', () => {
    expect(greet(9)).toBe('Good morning, Ada')
    expect(greet(13)).toBe('Good afternoon, Ada')
    expect(greet(18)).toBe('Good evening, Ada')
    expect(greet(2)).toBe('Good evening, Ada')
  })

  it('leaves the name out when there is none', () => {
    expect(greet(9, '')).toBe('Good morning')
    vi.stubGlobal('window', {})
    expect(getGreeting(new Date(2026, 11, 9, 9))).toBe('Good morning')
  })
})
