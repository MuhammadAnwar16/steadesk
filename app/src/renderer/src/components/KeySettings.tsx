import { useState } from 'react'
import { removeKey, type KeyProvider } from '../api'
import { useKeys } from '../hooks/useKeys'
import { KEY_NOTE, keyStatus, uncheckedKey } from '../utils/keys'
import ConfirmDialog from './ConfirmDialog'
import KeyForm from './KeyForm'

/** Settings: the API key of each provider. */
export default function KeySettings({ onChanged }: { onChanged: () => void }) {
  const { providers, error, reload } = useKeys()
  const [editing, setEditing] = useState<string | null>(null)
  const [removing, setRemoving] = useState<KeyProvider | null>(null)
  const [message, setMessage] = useState<{ id: string; text: string } | null>(null)

  const changed = (): void => {
    reload()
    onChanged()
  }
  const remove = async (p: KeyProvider): Promise<void> => {
    try {
      await removeKey(p.id)
      changed()
    } catch (e) {
      setMessage({ id: p.id, text: e instanceof Error ? e.message : "Couldn't remove the key." })
    }
  }

  return (
    <section>
      <h3>AI models</h3>
      <p className="key-note">{KEY_NOTE}</p>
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
      {providers?.map((p) => (
        <div key={p.id} className="key-provider">
          <div className="setting">
            <div>
              <strong>{p.label}</strong>
              <p>{keyStatus(p)}</p>
            </div>
            {!p.from_environment && editing !== p.id && (
              <div className="row">
                {p.configured && (
                  <button
                    type="button"
                    className="btn btn-quiet btn-sm"
                    aria-label={`Remove ${p.label} key`}
                    onClick={() => setRemoving(p)}
                  >
                    Remove
                  </button>
                )}
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  aria-label={`${p.configured ? 'Change' : 'Add'} ${p.label} key`}
                  onClick={() => {
                    setMessage(null)
                    setEditing(p.id)
                  }}
                >
                  {p.configured ? 'Change' : 'Add key'}
                </button>
              </div>
            )}
          </div>
          {message?.id === p.id && (
            <p className="key-message" role="alert">
              {message.text}
            </p>
          )}
          {editing === p.id && (
            <KeyForm
              provider={p}
              onCancel={() => setEditing(null)}
              onSaved={(verified) => {
                setEditing(null)
                setMessage(verified ? null : { id: p.id, text: uncheckedKey(p.label) })
                changed()
              }}
            />
          )}
        </div>
      ))}
      {removing && (
        <ConfirmDialog
          title={`Remove the ${removing.label} key?`}
          body={`Steadesk deletes it from this computer. It stays valid until you delete it in your ${removing.label} account.`}
          action="Remove"
          onConfirm={() => void remove(removing)}
          onClose={() => setRemoving(null)}
        />
      )}
    </section>
  )
}
