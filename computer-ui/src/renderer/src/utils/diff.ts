export interface DiffLine {
  kind: 'same' | 'add' | 'remove' | 'gap'
  text: string
}

const CONTEXT = 2
/** Above this the comparison gets slow; show old and new text as they are. */
const MAX_LINES = 600

/** What changes between two texts, line by line, with long unchanged parts left out. */
export function diffLines(before: string | null, after: string): DiffLine[] {
  const b = after.split('\n')
  if (!before) return b.map((text) => ({ kind: 'add', text }))
  const a = before.split('\n')
  if (a.length > MAX_LINES || b.length > MAX_LINES) {
    return [
      ...a.map((text): DiffLine => ({ kind: 'remove', text })),
      ...b.map((text): DiffLine => ({ kind: 'add', text }))
    ]
  }

  // Longest common subsequence, counted from the end
  const common = Array.from({ length: a.length + 1 }, () => new Uint16Array(b.length + 1))
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      common[i][j] =
        a[i] === b[j] ? common[i + 1][j + 1] + 1 : Math.max(common[i + 1][j], common[i][j + 1])
    }
  }
  const all: DiffLine[] = []
  let i = 0
  let j = 0
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      all.push({ kind: 'same', text: a[i++] })
      j++
    } else if (i < a.length && (j === b.length || common[i + 1][j] >= common[i][j + 1])) {
      all.push({ kind: 'remove', text: a[i++] })
    } else {
      all.push({ kind: 'add', text: b[j++] })
    }
  }

  const near = (at: number): boolean =>
    all.slice(Math.max(0, at - CONTEXT), at + CONTEXT + 1).some((l) => l.kind !== 'same')
  const out: DiffLine[] = []
  all.forEach((line, at) => {
    if (near(at)) out.push(line)
    else if (out.at(-1)?.kind !== 'gap') out.push({ kind: 'gap', text: '…' })
  })
  return out
}
