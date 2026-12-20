import { useState } from 'react'
import {
  AppWindow,
  ChevronRight,
  CircleAlert,
  FileSpreadsheet,
  FolderPen,
  Globe,
  MousePointer2,
  NotebookText,
  Plug,
  Search,
  SquareTerminal,
  type LucideIcon
} from 'lucide-react'
import type { AgentStep } from '../types'
import { frameUrl } from '../api'
import { describeAction } from '../utils/actionLabels'
import { formatParams } from '../utils/usage'
import CopyButton from './CopyButton'

const ICONS: Record<string, LucideIcon> = {
  files: FolderPen,
  shell: SquareTerminal,
  desktop: MousePointer2,
  browser: Globe,
  app: AppWindow,
  memory: NotebookText,
  web_search: Search,
  web_fetch: Globe,
  scrape: Globe,
  excel: FileSpreadsheet
}

/** Enough to read; a huge output would slow the page down. */
const MAX_OUTPUT = 20_000

interface RowProps {
  step: AgentStep
  index: number
  sessionId: string | null
  onOpenReplay: (stepIndex: number) => void
}

function Row({ step, index, sessionId, onOpenReplay }: RowProps) {
  const [open, setOpen] = useState(false)
  const [imageGone, setImageGone] = useState(false)
  const action = step.action!
  const about = describeAction(action)
  if (!about) return null

  const Icon = step.isError ? CircleAlert : (ICONS[action.name] ?? Plug)
  const command = action.name === 'shell' ? String(action.params?.command ?? '') : ''
  const input = command || formatParams(action.params, 12, 400).join('\n')
  const output = step.observation?.trim() ?? ''

  return (
    <li className={step.isError ? 'act-failed' : undefined}>
      <div className="act">
        <button
          type="button"
          className="act-toggle"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          <Icon size={14} aria-hidden />
          <span className="act-verb">{about.verb}</span>
          <span className={`act-detail truncate${about.mono ? ' mono' : ''}`}>{about.detail}</span>
          {step.isError && <span className="sr-only">(failed)</span>}
          <ChevronRight size={14} className="chevron" aria-hidden />
        </button>
        {step.frame && sessionId && !imageGone && (
          <button
            type="button"
            className="thumb"
            title={`Replay from step ${index + 1}`}
            aria-label={`Replay from step ${index + 1}`}
            onClick={() => onOpenReplay(index)}
          >
            <img
              src={frameUrl(sessionId, step.frame)}
              alt=""
              loading="lazy"
              draggable={false}
              onError={() => setImageGone(true)}
            />
          </button>
        )}
      </div>
      {open && (
        <div className="act-more">
          {input && (
            <div>
              <h4>{command ? 'Command' : 'Details'}</h4>
              <div className="code">
                <pre className="output">{input}</pre>
                <CopyButton text={input} />
              </div>
            </div>
          )}
          <div>
            <h4>{step.isError ? 'What went wrong' : 'Result'}</h4>
            {output ? (
              <div className="code">
                <pre className={`output${step.isError ? ' output-error' : ''}`}>
                  {output.slice(0, MAX_OUTPUT)}
                  {output.length > MAX_OUTPUT && '\n… (shortened)'}
                </pre>
                <CopyButton text={output} />
              </div>
            ) : (
              <p className="act-detail">Nothing was returned.</p>
            )}
          </div>
        </div>
      )}
    </li>
  )
}

interface Props {
  items: { step: AgentStep; index: number }[]
  sessionId: string | null
  onOpenReplay: (stepIndex: number) => void
}

/** What Steadesk did, one row per action. A row opens to show the exact input and result. */
export default function Activity({ items, sessionId, onOpenReplay }: Props) {
  return (
    <ul className="activity">
      {items.map(({ step, index }) => (
        <Row
          key={index}
          step={step}
          index={index}
          sessionId={sessionId}
          onOpenReplay={onOpenReplay}
        />
      ))}
    </ul>
  )
}
