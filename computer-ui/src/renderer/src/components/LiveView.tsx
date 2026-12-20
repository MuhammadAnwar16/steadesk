import { useState } from 'react'
import { ChevronRight, Play } from 'lucide-react'
import { useLiveScreen } from '../hooks/useLiveScreen'
import { IS_MAC } from '../utils/platform'

const STORAGE_KEY = 'steadesk-live-view-open'

/** What Steadesk sees, shown above the composer while a task runs. Open or closed is remembered. */
export default function LiveView({ onReplay }: { onReplay?: () => void }) {
  const [open, setOpen] = useState(() => localStorage.getItem(STORAGE_KEY) !== 'false')
  const { url, error, detail } = useLiveScreen(open)

  const toggle = (): void => {
    localStorage.setItem(STORAGE_KEY, String(!open))
    setOpen(!open)
  }

  return (
    <section className="panel" aria-label="Live view">
      <div className="live-head">
        <button type="button" onClick={toggle} aria-expanded={open}>
          <ChevronRight size={13} className="chevron" />
          Live view
        </button>
        {onReplay && (
          <button type="button" className="btn btn-quiet btn-sm" onClick={onReplay}>
            <Play size={11} />
            Replay so far
          </button>
        )}
      </div>
      {open && (
        <div className="live-body">
          {url && error !== 'permission' ? (
            <img src={url} alt="Your screen right now" draggable={false} />
          ) : error === 'permission' ? (
            <div className="empty" title={detail}>
              <strong>Steadesk can&apos;t see your screen</strong>
              <span>
                {IS_MAC
                  ? 'Turn on Screen Recording for Steadesk in System Settings › Privacy & Security, then reopen the app.'
                  : 'Taking a screenshot failed. Steadesk will keep trying.'}
              </span>
            </div>
          ) : (
            <div className="empty">
              {error ? "Couldn't load the live view. Trying again…" : 'Connecting to your screen…'}
            </div>
          )}
        </div>
      )}
    </section>
  )
}
