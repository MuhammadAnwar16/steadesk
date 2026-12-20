import { useEffect, useState, type FormEvent } from 'react'
import { X } from 'lucide-react'
import { changeSettings, fetchSettings, type BackendSettings } from '../api'
import { IS_MAC } from '../utils/platform'

type ListName = 'blocked_apps' | 'blocked_folders' | 'blocked_sites'

const LISTS: { name: ListName; label: string; placeholder: string }[] = [
  { name: 'blocked_apps', label: 'Apps', placeholder: 'App name' },
  {
    name: 'blocked_folders',
    label: 'Folders',
    placeholder: IS_MAC ? '~/Documents/Private' : 'C:\\Users\\you\\Private'
  },
  { name: 'blocked_sites', label: 'Websites', placeholder: 'mybank.com' }
]

const KEEP = [
  { days: 0, label: 'Until I delete the chat' },
  { days: 7, label: '7 days' },
  { days: 30, label: '30 days' },
  { days: 90, label: '90 days' }
]

const message = (e: unknown): string => (e instanceof Error ? e.message : "Couldn't save that.")

function BlockList({
  label,
  placeholder,
  values,
  onChange
}: {
  label: string
  placeholder: string
  values: string[]
  onChange: (values: string[]) => Promise<void>
}) {
  const [text, setText] = useState('')
  const [error, setError] = useState<string | null>(null)
  const change = async (next: string[]): Promise<boolean> => {
    setError(null)
    try {
      await onChange(next)
      return true
    } catch (e) {
      setError(message(e))
      return false
    }
  }
  const add = (e: FormEvent): void => {
    e.preventDefault()
    if (text.trim()) void change([...values, text.trim()]).then((ok) => ok && setText(''))
  }
  return (
    <div className="block-list">
      <strong>{label}</strong>
      {values.length > 0 && (
        <ul>
          {values.map((v) => (
            <li key={v}>
              <span className="truncate">{v}</span>
              <button
                type="button"
                aria-label={`Allow ${v} again`}
                title="Remove"
                onClick={() => void change(values.filter((x) => x !== v))}
              >
                <X size={12} />
              </button>
            </li>
          ))}
        </ul>
      )}
      <form className="key-row" onSubmit={add}>
        <input
          className="field"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={placeholder}
          aria-label={`Add to ${label.toLowerCase()}`}
          spellCheck={false}
        />
        <button type="submit" className="btn btn-secondary" disabled={!text.trim()}>
          Add
        </button>
      </form>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
    </div>
  )
}

/** Settings: what Steadesk may not touch, and what happens to the pictures it takes. */
export default function PrivacySettings() {
  const [settings, setSettings] = useState<BackendSettings | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    fetchSettings().then(setSettings, (e) => setError(message(e)))
  }, [])
  const save = async (changes: Partial<BackendSettings>): Promise<void> =>
    setSettings(await changeSettings(changes))
  const saveOrSay = (changes: Partial<BackendSettings>): void => {
    setError(null)
    save(changes).catch((e) => setError(message(e)))
  }

  return (
    <>
      <section>
        <h3>Off limits</h3>
        <p className="key-note">
          Steadesk won&apos;t open, read or click these, and covers these apps in its screenshots.
          Websites count in the browser Steadesk controls, so add your own browser as an app to keep
          it out of that too.
        </p>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        {settings &&
          LISTS.map(({ name, label, placeholder }) => (
            <BlockList
              key={name}
              label={label}
              placeholder={placeholder}
              values={settings[name]}
              onChange={(values) => save({ [name]: values })}
            />
          ))}
      </section>
      {settings && (
        <section>
          <div className="setting">
            <div>
              <h3 id="mouse-label" style={{ margin: 0 }}>
                Pause when I move the mouse
              </h3>
              <p>The task waits until you press Resume.</p>
            </div>
            <button
              type="button"
              role="switch"
              className="switch"
              aria-checked={settings.pause_on_mouse}
              aria-labelledby="mouse-label"
              onClick={() => saveOrSay({ pause_on_mouse: !settings.pause_on_mouse })}
            />
          </div>
        </section>
      )}
      {settings && (
        <section>
          <div className="setting">
            <div>
              <h3 id="keep-label" style={{ margin: 0 }}>
                Keep replay pictures
              </h3>
              <p>
                They are stored on this computer. While it works, Steadesk also sends pictures of
                your screen to your AI provider, so close anything it shouldn&apos;t see.
              </p>
            </div>
            <select
              className="field select"
              aria-labelledby="keep-label"
              value={settings.replay_days}
              onChange={(e) => saveOrSay({ replay_days: Number(e.target.value) })}
            >
              {KEEP.map((k) => (
                <option key={k.days} value={k.days}>
                  {k.label}
                </option>
              ))}
            </select>
          </div>
        </section>
      )}
    </>
  )
}
