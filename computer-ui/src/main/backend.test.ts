import { describe, expect, it, vi } from 'vitest'

// backend.ts imports electron's `app`; splitCommand doesn't need it.
vi.mock('electron', () => ({ app: {}, BrowserWindow: {} }))

const { splitCommand } = await import('./backend')

describe('splitCommand', () => {
  it('splits on whitespace', () => {
    expect(splitCommand('uv run python server.py')).toEqual(['uv', 'run', 'python', 'server.py'])
    expect(splitCommand('  node   mock.mjs  ')).toEqual(['node', 'mock.mjs'])
    expect(splitCommand('a\tb')).toEqual(['a', 'b'])
  })

  it('keeps quoted arguments together and strips the quotes', () => {
    expect(splitCommand('node "/path with spaces/mock.mjs" --x')).toEqual([
      'node',
      '/path with spaces/mock.mjs',
      '--x'
    ])
    expect(splitCommand(`python -c 'print("hi there")'`)).toEqual([
      'python',
      '-c',
      'print("hi there")'
    ])
  })

  it('joins quoted and unquoted parts of one word', () => {
    expect(splitCommand('--dir="C:\\Program Files\\x"')).toEqual(['--dir=C:\\Program Files\\x'])
  })

  it('keeps empty quoted arguments', () => {
    expect(splitCommand('cmd "" end')).toEqual(['cmd', '', 'end'])
  })

  it('returns [] for an empty command', () => {
    expect(splitCommand('')).toEqual([])
    expect(splitCommand('   ')).toEqual([])
  })
})
