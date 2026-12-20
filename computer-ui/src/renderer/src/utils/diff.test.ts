import { describe, expect, it } from 'vitest'
import { diffLines } from './diff'

const short = (before: string | null, after: string): string[] =>
  diffLines(before, after).map(
    (l) => ({ same: ' ', add: '+', remove: '-', gap: '' })[l.kind] + l.text
  )

describe('diffLines', () => {
  it('shows a new file as added lines', () => {
    expect(short(null, 'a\nb')).toEqual(['+a', '+b'])
  })
  it('keeps what stays and marks what changes', () => {
    expect(short('a\nb\nc', 'a\nx\nc')).toEqual([' a', '-b', '+x', ' c'])
  })
  it('leaves out long unchanged parts', () => {
    expect(short('1\n2\n3\n4\n5\n6\n7\nend', '1\n2\n3\n4\n5\n6\n7\nEND')).toEqual([
      '…',
      ' 6',
      ' 7',
      '-end',
      '+END'
    ])
  })
  it('has nothing to show for equal texts', () => {
    expect(short('a\nb', 'a\nb')).toEqual(['…'])
  })
})
