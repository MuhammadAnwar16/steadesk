import { useUpdates, type UpdateState } from '../hooks/useUpdates'

const STATUS: Record<UpdateState['phase'], (next?: string) => string> = {
  off: () => 'This build doesn’t update itself.',
  idle: () => 'Updates install when you quit Steadesk.',
  checking: () => 'Looking for a new version…',
  current: () => 'You have the latest version.',
  downloading: (next) => `Downloading version ${next}…`,
  ready: (next) => `Version ${next} is ready. It installs when you quit, or now.`,
  failed: () => 'Couldn’t get the update. Steadesk tries again later.'
}

export default function UpdateSettings({ busy }: { busy: boolean }) {
  const state = useUpdates()
  if (!state) return null
  const { phase, version, next } = state
  return (
    <section>
      <div className="setting">
        <div>
          <h3 style={{ margin: 0 }}>Version {version}</h3>
          <p role="status">{STATUS[phase](next)}</p>
        </div>
        {phase === 'ready' ? (
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy}
            title={busy ? 'A task is running' : undefined}
            onClick={() => void window.windowAPI.updates.install()}
          >
            Restart and update
          </button>
        ) : (
          ['idle', 'current', 'failed'].includes(phase) && (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => void window.windowAPI.updates.check()}
            >
              Check now
            </button>
          )
        )}
      </div>
    </section>
  )
}
