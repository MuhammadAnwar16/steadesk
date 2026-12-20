import { useState } from 'react'
import { useKeys } from '../hooks/useKeys'
import { KEY_NOTE, uncheckedKey } from '../utils/keys'
import KeyForm from './KeyForm'
import Segmented from './Segmented'

/** First run: takes the composer's place until there is a key. */
export default function KeySetup({ onSaved }: { onSaved: (warning?: string) => void }) {
  const { providers, error, reload } = useKeys()
  const [picked, setPicked] = useState<string | null>(null)
  const provider = providers?.find((p) => p.id === picked) ?? providers?.[0]

  return (
    <section className="composer status-card" aria-labelledby="key-setup-title">
      <div className="setting">
        <h2 id="key-setup-title" className="key-title">
          Connect an AI model
        </h2>
        {provider && providers && (
          <Segmented
            labelledBy="key-setup-title"
            value={provider.id}
            onChange={setPicked}
            options={providers.map((p) => ({ value: p.id, label: p.label }))}
          />
        )}
      </div>
      <p>
        Steadesk works with your own API key. {KEY_NOTE} Pictures of your screen go to that provider
        while Steadesk works.
      </p>
      {provider && (
        <KeyForm
          key={provider.id}
          provider={provider}
          // Switching provider keeps the focus on the choice
          autoFocus={!picked}
          onSaved={(verified) => onSaved(verified ? undefined : uncheckedKey(provider.label))}
        />
      )}
      {error && (
        <div className="row">
          <p className="form-error" role="alert">
            {error}
          </p>
          <button type="button" className="btn btn-secondary btn-sm" onClick={reload}>
            Try again
          </button>
        </div>
      )}
    </section>
  )
}
