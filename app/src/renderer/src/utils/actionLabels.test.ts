import { describe, expect, it } from 'vitest'
import { describeAction, getActionLabel } from './actionLabels'

const label = (name: string, params: Record<string, unknown> = {}): string | null =>
  getActionLabel({ name, params })

describe('getActionLabel', () => {
  it('hides the done tool', () => {
    expect(label('done', { result: 'ok' })).toBeNull()
  })

  it('labels desktop actions', () => {
    expect(label('desktop', { action: 'click' })).toBe('Clicking')
    expect(label('desktop', { action: 'shortcut', text: 'cmd+c' })).toBe('Pressing cmd+c')
    expect(label('desktop', { action: 'shortcut' })).toBe('Pressing shortcut')
    expect(label('desktop', { action: 'mystery' })).toBe('Using desktop')
    expect(label('desktop')).toBe('Using desktop')
  })

  it('labels browser actions, showing the domain when navigating', () => {
    expect(label('browser', { action: 'navigate', url: 'https://www.example.com/a?b' })).toBe(
      'Navigating to example.com'
    )
    expect(label('browser', { action: 'navigate', url: 'not a url' })).toBe('Navigating to page')
    expect(label('browser', { action: 'navigate' })).toBe('Navigating to page')
    expect(label('browser', { action: 'press_key', key: 'Enter' })).toBe('Pressing Enter')
    expect(label('browser', { action: 'open_tab' })).toBe('Opening new tab')
    expect(label('browser', { action: 'mystery' })).toBe('Using browser')
  })

  it('labels app and memory modes', () => {
    expect(label('app', { mode: 'launch', name: 'Safari' })).toBe('Launching Safari')
    expect(label('app', { mode: 'switch' })).toBe('Switching to app')
    expect(label('app', { mode: 'resize' })).toBe('Resizing window')
    expect(label('app')).toBe('Managing app')
    expect(label('memory', { mode: 'write' })).toBe('Saving to memory')
    expect(label('memory')).toBe('Using memory')
  })

  it('labels the remaining tools', () => {
    expect(label('shell', { command: 'ls' })).toBe('Running command')
    expect(label('scrape')).toBe('Scraping page')
    expect(label('github_search')).toBe('Using github_search')
  })
})

describe('describeAction', () => {
  const say = (name: string, params: Record<string, unknown> = {}): string | null => {
    const d = describeAction({ name, params })
    return d && [d.verb, d.detail].filter(Boolean).join(' ')
  }

  it('says what was done and to what', () => {
    expect(say('shell', { command: 'ls\n  ~/Downloads' })).toBe('Ran ls ~/Downloads')
    expect(say('desktop', { action: 'type', text: 'hello' })).toBe('Typed \u201chello\u201d')
    expect(say('desktop', { action: 'shortcut', text: 'cmd+c' })).toBe('Pressed cmd+c')
    expect(say('browser', { action: 'navigate', url: 'https://www.example.com/a' })).toBe(
      'Opened example.com'
    )
    expect(say('app', { mode: 'launch', name: 'Notes' })).toBe('Opened Notes')
    expect(say('web_search', { query: 'weather' })).toBe('Searched the web for \u201cweather\u201d')
    expect(say('excel', { action: 'range', file_path: '/Users/x/sales.xlsx' })).toBe(
      'Worked in Excel sales.xlsx'
    )
    expect(say('gmail__search_messages')).toBe('Used Gmail search messages')
  })

  it('copes with missing or unknown details', () => {
    expect(say('done')).toBeNull()
    expect(say('shell')).toBe('Ran a command')
    expect(say('desktop', { action: 'mystery' })).toBe('Used the desktop')
    expect(say('brand_new_tool')).toBe('Used brand new tool')
    expect(describeAction({ name: 'memory', params: undefined as never })?.verb).toBe(
      'Used its notes'
    )
  })
})
