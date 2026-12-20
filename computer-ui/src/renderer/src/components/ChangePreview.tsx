import type { FileChange } from '../types'
import { diffLines } from '../utils/diff'

const SHOWN = 100

/** In an approval: which files are touched, or how a text will read afterwards. */
export default function ChangePreview({ changes }: { changes: FileChange[] }) {
  const [first] = changes
  if (first.after !== undefined) {
    const lines = diffLines(first.before ?? null, first.after)
    return (
      <div className="diff" tabIndex={0} aria-label={`Text of ${first.path}`}>
        {first.note && <p>{first.note}</p>}
        {lines.map((line, i) => (
          <div key={i} className={`diff-${line.kind}`}>
            <span aria-hidden>{{ add: '+', remove: '−', same: ' ', gap: ' ' }[line.kind]}</span>
            {line.kind === 'remove' && <span className="sr-only">Removed: </span>}
            {line.kind === 'add' && <span className="sr-only">Added: </span>}
            {line.text || ' '}
          </div>
        ))}
      </div>
    )
  }
  return (
    <ul className="file-list" tabIndex={0} aria-label="Files">
      {changes.slice(0, SHOWN).map((c, i) => (
        <li key={i}>
          <span className="mono">{c.path}</span>
          {c.to && <span className="mono file-to">→ {c.to}</span>}
          {c.note && <span className="file-note">{c.note}</span>}
        </li>
      ))}
      {changes.length > SHOWN && <li>and {changes.length - SHOWN} more</li>}
    </ul>
  )
}
