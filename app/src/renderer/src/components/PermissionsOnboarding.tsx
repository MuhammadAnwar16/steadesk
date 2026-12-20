import { Check } from 'lucide-react'
import type { usePermissions } from '../hooks/usePermissions'

/** macOS only: the permissions Steadesk needs, with a button to turn on each missing one. */
export default function PermissionsOnboarding({
  state
}: {
  state: ReturnType<typeof usePermissions>
}) {
  const { permissions, missing, busyId, grant, show, dismiss } = state
  if (!show) return null

  return (
    <section aria-label="macOS permissions" className="panel status-card permissions">
      <div>
        <strong>
          {missing ? 'Steadesk needs your permission to use this Mac' : "You're all set"}
        </strong>
        <p>
          {missing
            ? 'Turn these on in System Settings › Privacy & Security. macOS may ask you to reopen Steadesk afterwards.'
            : 'Steadesk can now see and control your screen.'}
        </p>
      </div>
      <ul>
        {permissions.map((p) => (
          <li key={p.id}>
            <div>
              <strong>{p.label}</strong>
              <p>{p.description}</p>
            </div>
            {p.granted ? (
              <span className="granted">
                <Check size={14} />
                On
              </span>
            ) : (
              <button
                type="button"
                className="btn btn-primary"
                disabled={busyId === p.id}
                onClick={() => void grant(p)}
              >
                Turn on…
              </button>
            )}
          </li>
        ))}
      </ul>
      {missing && (
        <div className="row">
          <button type="button" className="btn btn-quiet" onClick={dismiss}>
            Continue anyway
          </button>
        </div>
      )}
    </section>
  )
}
