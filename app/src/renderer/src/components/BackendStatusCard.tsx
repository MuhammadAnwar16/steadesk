import { CircleAlert } from 'lucide-react'
import type { BackendInfo } from '../api'
import CopyButton from './CopyButton'

interface Props {
  info: BackendInfo | null
  onRetry: () => void
}

/** Stands in for the composer while the backend is starting, or after it failed to start. */
export default function BackendStatusCard({ info, onRetry }: Props) {
  if (!info || info.status === 'starting') {
    return (
      <div className="composer status-card" role="status">
        <div className="status-line">
          <span className="lamp lamp-working" aria-hidden />
          Starting Steadesk…
        </div>
        <p>The first launch can take a minute.</p>
      </div>
    )
  }
  if (info.status !== 'failed') return null

  return (
    <div className="composer status-card" role="alert">
      <div className="status-line">
        <CircleAlert size={16} />
        Steadesk couldn&apos;t start
      </div>
      <p>The part that runs your tasks stopped with this message:</p>
      {info.error && <pre className="output">{info.error}</pre>}
      <div className="row">
        <button type="button" className="btn btn-primary" onClick={onRetry}>
          Try again
        </button>
        {info.logPath && (
          <div className="log-path">
            <span className="truncate" title={info.logPath}>
              {info.logPath}
            </span>
            <CopyButton text={info.logPath} label="Copy log path" />
          </div>
        )}
      </div>
    </div>
  )
}
