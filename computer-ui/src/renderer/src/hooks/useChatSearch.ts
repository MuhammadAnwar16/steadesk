import { useEffect, useState } from 'react'
import { searchChats } from '../api'

/** Text found inside chats: chat id → the place it was found. Empty until there is something to look for. */
export function useChatSearch(text: string): Map<string, string> {
  const query = text.trim()
  const [found, setFound] = useState<{ query: string; hits: Map<string, string> }>()

  useEffect(() => {
    if (query.length < 2) return
    let current = true
    const id = setTimeout(() => {
      searchChats(query).then(
        (results) => {
          if (current)
            setFound({ query, hits: new Map(results.map((r) => [r.id, r.snippet] as const)) })
        },
        () => {} // titles are still searched
      )
    }, 200)
    return () => {
      current = false
      clearTimeout(id)
    }
  }, [query])

  return found && found.query === query ? found.hits : EMPTY
}

const EMPTY = new Map<string, string>()
