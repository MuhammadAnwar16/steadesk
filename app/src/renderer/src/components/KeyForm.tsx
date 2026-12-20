import { useState } from 'react'
import { ExternalLink } from 'lucide-react'
import { saveKey, type KeyProvider } from '../api'

interface Props {
  provider: KeyProvider
  /** `verified` is false when the key was saved but the provider couldn't be asked */
  onSaved: (verified: boolean) => void
  onCancel?: () => void
  autoFocus?: boolean
}

/**
 * Paste an API key and save it. The text stays hidden, with no way to show it:
 * Steadesk takes pictures of this screen.
 */
export default function KeyForm({ provider, onSaved, onCancel, autoFocus = true }: Props) {
  const [key, setKey] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const errorId = `key-error-${provider.id}`

  const save = async (): Promise<void> => {
    setSaving(true)
    setError(null)
    try {
      onSaved(await saveKey(provider.id, key.trim()))
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save the key.")
      setSaving(false)
    }
  }

  return (
    <form
      className="key-form"
      onSubmit={(e) => {
        e.preventDefault()
        if (key.trim() && !saving) void save()
      }}
    >
      <div className="key-row">
        <input
          className="field"
          type="password"
          value={key}
          onChange={(e) => {
            setKey(e.target.value)
            setError(null)
          }}
          placeholder="Paste your API key"
          aria-label={`${provider.label} API key`}
          aria-invalid={!!error}
          aria-describedby={error ? errorId : undefined}
          autoComplete="off"
          spellCheck={false}
          readOnly={saving}
          autoFocus={autoFocus}
        />
        <button type="submit" className="btn btn-primary" disabled={!key.trim() || saving}>
          {saving ? 'Checking…' : 'Save key'}
        </button>
        {onCancel && (
          <button type="button" className="btn btn-quiet" onClick={onCancel} disabled={saving}>
            Cancel
          </button>
        )}
      </div>
      {error && (
        <p id={errorId} className="form-error" role="alert">
          {error}
        </p>
      )}
      <a className="key-link" href={provider.key_url} target="_blank" rel="noreferrer">
        Get a key from {provider.label}
        <ExternalLink size={12} />
      </a>
    </form>
  )
}
