import { useState, useEffect, useCallback, useRef } from 'react'
import { ExternalLink, Plug } from 'lucide-react'
import { fetchConnectors, connectConnector, disconnectConnector } from '../api'
import type { ConnectorStatus } from '../api'
import { CONNECTOR_META } from '../utils/connectorMeta'
import ConfirmDialog from './ConfirmDialog'

/** A search box is only worth its space once the list is long. */
const SEARCH_FROM = 9

type LoadState = 'loading' | 'ready' | 'unreachable'

function errMessage(err: unknown, fallback: string): string {
  return err instanceof Error && err.message ? err.message : fallback
}

function Logo({ id }: { id: string }) {
  const meta = CONNECTOR_META[id]
  return (
    <span className="connector-logo" style={{ background: meta?.bgColor }}>
      {meta ? (
        <img
          src={meta.logo}
          alt=""
          draggable={false}
          style={{ filter: meta.invertIcon ? 'brightness(0) invert(1)' : undefined }}
        />
      ) : (
        <Plug size={18} />
      )}
    </span>
  )
}

interface TokenFormProps {
  connector: ConnectorStatus
  busy: boolean
  onSave: (token: string) => void
  onCancel: () => void
}

/** The token stays hidden: Steadesk takes pictures of this screen. */
function TokenForm({ connector, busy, onSave, onCancel }: TokenFormProps) {
  const [token, setToken] = useState('')
  const label = connector.token_label || 'Access token'
  return (
    <form
      className="key-form"
      onSubmit={(e) => {
        e.preventDefault()
        if (token.trim() && !busy) onSave(token.trim())
      }}
    >
      <p>{connector.token_hint}</p>
      <div className="key-row">
        <input
          className="field"
          type="password"
          value={token}
          placeholder={label}
          aria-label={`${connector.name} ${label.toLowerCase()}`}
          autoComplete="off"
          spellCheck={false}
          autoFocus
          onChange={(e) => setToken(e.target.value)}
        />
        <button type="submit" className="btn btn-primary" disabled={!token.trim() || busy}>
          {busy ? 'Checking…' : 'Connect'}
        </button>
        <button type="button" className="btn btn-quiet" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
      </div>
      {connector.token_url && (
        <a className="key-link" href={connector.token_url} target="_blank" rel="noreferrer">
          Make a token
          <ExternalLink size={12} />
        </a>
      )}
    </form>
  )
}

export default function ConnectorsPage() {
  const [search, setSearch] = useState('')
  const [leaving, setLeaving] = useState<ConnectorStatus | null>(null)
  const [statuses, setStatuses] = useState<ConnectorStatus[]>([])
  const [loadState, setLoadState] = useState<LoadState>('loading')
  const [busyIds, setBusyIds] = useState<Set<string>>(new Set())
  /** Connector whose access token is being entered */
  const [pasting, setPasting] = useState<string | null>(null)
  const [errors, setErrors] = useState<Record<string, string>>({})

  // OAuth polling timers — cleared on unmount
  const pollsRef = useRef<
    Map<
      string,
      { interval: ReturnType<typeof setInterval>; timeout: ReturnType<typeof setTimeout> }
    >
  >(new Map())

  const clearBusy = (id: string) =>
    setBusyIds((prev) => {
      const n = new Set(prev)
      n.delete(id)
      return n
    })

  const setError = (id: string, message?: string) =>
    setErrors((prev) => {
      const n = { ...prev }
      if (message) n[id] = message
      else delete n[id]
      return n
    })

  const stopPolling = (id: string) => {
    const p = pollsRef.current.get(id)
    if (p) {
      clearInterval(p.interval)
      clearTimeout(p.timeout)
      pollsRef.current.delete(id)
    }
  }

  const refreshStatuses = useCallback(
    () =>
      fetchConnectors().then(
        (list) => {
          setStatuses(list)
          setLoadState('ready')
        },
        () => setLoadState('unreachable')
      ),
    []
  )

  useEffect(() => {
    void refreshStatuses()
    const polls = pollsRef.current
    return () => {
      for (const p of polls.values()) {
        clearInterval(p.interval)
        clearTimeout(p.timeout)
      }
      polls.clear()
    }
  }, [refreshStatuses])

  const handleConnect = async (id: string, token?: string) => {
    setBusyIds((prev) => new Set(prev).add(id))
    setError(id)
    try {
      const result = await connectConnector(id, token)
      setPasting(null)
      if (result.auth_url) {
        // OAuth flow — open in system browser, then poll until connected
        window.open(result.auth_url, '_blank')
        stopPolling(id)
        const interval = setInterval(async () => {
          try {
            const list = await fetchConnectors()
            const now = list.find((c) => c.id === id)
            if (now?.connected || now?.error) {
              if (now.error) setError(id, now.error)
              stopPolling(id)
              setStatuses(list)
              clearBusy(id)
            }
          } catch {
            // backend momentarily unreachable — keep polling
          }
        }, 2000)
        // Stop polling after 5 minutes
        const timeout = setTimeout(() => {
          stopPolling(id)
          clearBusy(id)
          setError(id, 'The sign-in took too long. Try connecting again.')
        }, 300_000)
        pollsRef.current.set(id, { interval, timeout })
      } else {
        await refreshStatuses()
        clearBusy(id)
      }
    } catch (err) {
      setError(id, errMessage(err, "Couldn't connect."))
      clearBusy(id)
    }
  }

  const handleDisconnect = async (id: string) => {
    setBusyIds((prev) => new Set(prev).add(id))
    setError(id)
    try {
      await disconnectConnector(id)
      await refreshStatuses()
    } catch (err) {
      setError(id, errMessage(err, "Couldn't disconnect."))
    } finally {
      clearBusy(id)
    }
  }

  const shown = statuses.filter((c) => c.name.toLowerCase().includes(search.trim().toLowerCase()))

  return (
    <div className="page">
      <div className="column">
        <h1>Connectors</h1>
        <p className="page-intro">Let Steadesk work in your other apps.</p>

        {statuses.length >= SEARCH_FROM && (
          <input
            className="field"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search connectors"
            aria-label="Search connectors"
          />
        )}

        {loadState === 'loading' && <div className="empty">Loading…</div>}
        {loadState === 'unreachable' && (
          <div className="empty" role="alert">
            <strong>Couldn&apos;t load your connectors</strong>
            <span>Steadesk may still be starting.</span>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => {
                setLoadState('loading')
                void refreshStatuses()
              }}
            >
              Try again
            </button>
          </div>
        )}
        {loadState === 'ready' && shown.length === 0 && (
          <div className="empty">
            {search ? `No connectors match “${search}”.` : 'No connectors are available yet.'}
          </div>
        )}
        {loadState === 'ready' && shown.length > 0 && (
          <ul>
            {shown.map((c) => {
              const busy = busyIds.has(c.id)
              return (
                <li key={c.id} className="connector">
                  <Logo id={c.id} />
                  <div className="connector-text">
                    <strong>{c.name}</strong>
                    <p>{CONNECTOR_META[c.id]?.description}</p>
                    {!c.connected && !!c.missing?.length && (
                      <p className="connector-setup">
                        {c.auth_type === 'google'
                          ? 'Needs your own Google client ID. docs/connectors.md explains how to make one.'
                          : `Needs ${c.missing.join(' and ')} in .env.`}
                      </p>
                    )}
                    {pasting === c.id && !c.connected && (
                      <TokenForm
                        connector={c}
                        busy={busy}
                        onSave={(token) => void handleConnect(c.id, token)}
                        onCancel={() => setPasting(null)}
                      />
                    )}
                    {errors[c.id] && (
                      <p className="form-error" role="alert">
                        {errors[c.id]}
                      </p>
                    )}
                  </div>
                  {c.connected && (
                    <span className="granted" title={c.tools.map((t) => t.name).join('\n')}>
                      Connected
                    </span>
                  )}
                  {(pasting !== c.id || c.connected) && (
                    <button
                      type="button"
                      className={`btn ${c.connected ? 'btn-quiet' : 'btn-secondary'}`}
                      disabled={busy || (!c.connected && !!c.missing?.length)}
                      aria-label={`${c.connected ? 'Disconnect' : 'Connect'} ${c.name}`}
                      onClick={() => {
                        if (c.connected) setLeaving(c)
                        else if (c.auth_type === 'token') setPasting(c.id)
                        else void handleConnect(c.id)
                      }}
                    >
                      {busy
                        ? c.connected
                          ? 'Disconnecting…'
                          : 'Connecting…'
                        : c.connected
                          ? 'Disconnect'
                          : 'Connect'}
                    </button>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </div>
      {leaving && (
        <ConfirmDialog
          title={`Disconnect ${leaving.name}?`}
          body="Steadesk forgets the sign-in. You can connect again at any time."
          action="Disconnect"
          onConfirm={() => void handleDisconnect(leaving.id)}
          onClose={() => setLeaving(null)}
        />
      )}
    </div>
  )
}
