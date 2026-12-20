import { useEffect, useState } from 'react'

const svg = { width: 10, height: 10, fill: 'none', stroke: 'currentColor', strokeWidth: 1.1 }

/** Minimize, maximize and close for Windows and Linux (macOS draws its own). */
export default function WindowControls() {
  const [maximized, setMaximized] = useState(false)

  // Snapping and double-clicking the title bar also change it
  useEffect(() => {
    const sync = (): void => {
      void window.windowAPI.isMaximized().then(setMaximized)
    }
    sync()
    window.addEventListener('resize', sync)
    return () => window.removeEventListener('resize', sync)
  }, [])

  const size = maximized ? 'Restore' : 'Maximize'
  return (
    <div className="window-controls no-drag">
      <button
        type="button"
        title="Minimize"
        aria-label="Minimize"
        onClick={() => window.windowAPI.minimize()}
      >
        <svg {...svg}>
          <path d="M0 5h10" />
        </svg>
      </button>
      <button
        type="button"
        title={size}
        aria-label={size}
        onClick={() => window.windowAPI.maximize()}
      >
        <svg {...svg}>
          {maximized ? (
            <path d="M.5 2.5h7v7h-7zM2.5 2.5v-2h7v7h-2" />
          ) : (
            <rect x=".5" y=".5" width="9" height="9" />
          )}
        </svg>
      </button>
      <button
        type="button"
        className="window-close"
        title="Close"
        aria-label="Close"
        onClick={() => window.windowAPI.close()}
      >
        <svg {...svg}>
          <path d="M.5.5l9 9M9.5.5l-9 9" />
        </svg>
      </button>
    </div>
  )
}
