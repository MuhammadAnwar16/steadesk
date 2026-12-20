import { useRef, type KeyboardEvent, type ReactNode, type Ref } from 'react'
import { ArrowUp, Paperclip, Pause, Play, Square, X } from 'lucide-react'
import type { Attachment } from '../types'

interface Props {
  ref?: Ref<HTMLTextAreaElement>
  value: string
  onChange: (value: string) => void
  onSend: () => void
  placeholder: string
  /** Why sending isn't possible right now (the text can still be edited) */
  blocked?: string
  /** Files for the next task. Left out when none can be added. */
  files?: Attachment[]
  onAddFiles?: (files: File[]) => void
  onRemoveFile?: (path: string) => void
  /** A file is being dragged over the window */
  dropping?: boolean
  /** Shows Stop; Send appears next to it once there is text */
  onStop?: () => void
  stopping?: boolean
  /** Shows Pause (or Resume) next to Stop */
  onPause?: () => void
  paused?: boolean
  /** Left side of the toolbar */
  children?: ReactNode
}

/** Message box with its toolbar. Enter sends, Shift+Enter adds a line. */
export default function Composer({
  ref,
  value,
  onChange,
  onSend,
  placeholder,
  blocked,
  files = [],
  onAddFiles,
  onRemoveFile,
  dropping,
  onStop,
  stopping,
  onPause,
  paused,
  children
}: Props) {
  const canSend = !!value.trim() && !blocked
  const picker = useRef<HTMLInputElement>(null)

  const onKeyDown = (e: KeyboardEvent): void => {
    // Enter also confirms a word in Japanese, Chinese and Korean input
    if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return
    e.preventDefault()
    if (canSend) onSend()
  }

  return (
    <div className={`composer no-drag${dropping ? ' composer-drop' : ''}`}>
      {files.length > 0 && (
        <ul className="file-chips" aria-label="Attached files">
          {files.map((f) => (
            <li key={f.path} title={f.path}>
              <Paperclip size={12} aria-hidden />
              <span className="truncate">{f.name}</span>
              <button
                type="button"
                aria-label={`Remove ${f.name}`}
                onClick={() => onRemoveFile?.(f.path)}
              >
                <X size={12} />
              </button>
            </li>
          ))}
        </ul>
      )}
      <textarea
        ref={ref}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={onKeyDown}
        onPaste={(e) => {
          const pasted = [...e.clipboardData.files]
          if (!onAddFiles || pasted.length === 0) return
          e.preventDefault()
          onAddFiles(pasted)
        }}
        placeholder={dropping ? 'Drop files to attach them' : placeholder}
        aria-label={placeholder}
        rows={1}
        autoFocus
      />
      <div className="composer-bar">
        {onAddFiles && (
          <>
            <button
              type="button"
              className="icon-btn"
              title="Attach files"
              aria-label="Attach files"
              onClick={() => picker.current?.click()}
            >
              <Paperclip size={15} />
            </button>
            <input
              ref={picker}
              type="file"
              multiple
              hidden
              onChange={(e) => {
                onAddFiles([...(e.target.files ?? [])])
                e.target.value = ''
              }}
            />
          </>
        )}
        {children}
        <span className="composer-spacer" />
        {onPause && (
          <button
            type="button"
            className="icon-btn"
            onClick={onPause}
            disabled={stopping}
            title={paused ? 'Resume' : 'Pause'}
            aria-label={paused ? 'Resume task' : 'Pause task'}
          >
            {paused ? <Play size={15} /> : <Pause size={15} />}
          </button>
        )}
        {onStop && (
          <button
            type="button"
            className="send stop"
            onClick={onStop}
            disabled={stopping}
            title="Stop"
            aria-label="Stop task"
          >
            <Square size={11} fill="currentColor" />
          </button>
        )}
        {(!onStop || canSend) && (
          <button
            type="button"
            className="send"
            onClick={onSend}
            disabled={!canSend}
            title={blocked ?? 'Send'}
            aria-label="Send"
          >
            <ArrowUp size={16} strokeWidth={2.4} />
          </button>
        )}
      </div>
    </div>
  )
}
