import { X } from 'lucide-react'
import { useTheme, type ThemeMode } from '../hooks/useTheme'
import { keysFor } from '../utils/platform'
import Dialog from './Dialog'
import KeySettings from './KeySettings'
import PrivacySettings from './PrivacySettings'
import Segmented from './Segmented'
import UpdateSettings from './UpdateSettings'

const THEMES: { value: ThemeMode; label: string }[] = [
  { value: 'system', label: 'System' },
  { value: 'light', label: 'Light' },
  { value: 'dark', label: 'Dark' }
]

const SHORTCUTS = [
  ['New task', 'mod+n'],
  ['Search chats', 'mod+k'],
  ['Show or hide the sidebar', 'mod+b'],
  ['Stop the task', 'mod+.'],
  ['Stop from any app', 'mod+shift+.'],
  ['Approve a request', 'mod+enter'],
  ['Ask from anywhere', 'mod+shift+space'],
  ['Settings', 'mod+,']
]

interface Props {
  /** A task is running */
  busy: boolean
  notify: boolean
  onNotify: (on: boolean) => void
  onKeysChanged: () => void
  onClose: () => void
}

export default function SettingsDialog({ busy, notify, onNotify, onKeysChanged, onClose }: Props) {
  const { mode, setMode } = useTheme()

  return (
    <Dialog label="Settings" className="settings" onClose={onClose}>
      <header className="settings-head">
        <h2>Settings</h2>
        <button type="button" className="icon-btn" onClick={onClose} aria-label="Close settings">
          <X size={16} />
        </button>
      </header>
      <KeySettings onChanged={onKeysChanged} />
      <section>
        <div className="setting">
          <h3 id="theme-label" style={{ margin: 0 }}>
            Appearance
          </h3>
          <Segmented labelledBy="theme-label" options={THEMES} value={mode} onChange={setMode} />
        </div>
      </section>
      <section>
        <div className="setting">
          <div>
            <h3 id="notify-label" style={{ margin: 0 }}>
              Notifications
            </h3>
            <p>When Steadesk needs your approval or finishes, and you are in another app.</p>
          </div>
          <button
            type="button"
            role="switch"
            className="switch"
            aria-checked={notify}
            aria-labelledby="notify-label"
            onClick={() => onNotify(!notify)}
          />
        </div>
      </section>
      <PrivacySettings />
      <section>
        <h3>Keyboard shortcuts</h3>
        <dl className="shortcuts">
          {SHORTCUTS.map(([label, combo]) => (
            <div key={combo} style={{ display: 'contents' }}>
              <dt>{label}</dt>
              <dd>
                {keysFor(combo).map((k) => (
                  <kbd key={k}>{k}</kbd>
                ))}
              </dd>
            </div>
          ))}
        </dl>
      </section>
      <UpdateSettings busy={busy} />
    </Dialog>
  )
}
