import { useCallback, useEffect, useState } from 'react'
import { fetchKeys, type KeyProvider } from '../api'

export function useKeys() {
  const [providers, setProviders] = useState<KeyProvider[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  const reload = useCallback(() => {
    fetchKeys().then(
      (list) => {
        setProviders(list)
        setError(null)
      },
      () => setError("Couldn't load your API keys.")
    )
  }, [])
  useEffect(reload, [reload])

  return { providers, error, reload }
}
