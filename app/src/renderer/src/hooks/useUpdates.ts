import { useEffect, useState } from 'react'

export type UpdateState = Awaited<ReturnType<Window['windowAPI']['updates']['get']>>

export function useUpdates(): UpdateState | null {
  const [state, setState] = useState<UpdateState | null>(null)
  useEffect(() => {
    void window.windowAPI.updates.get().then(setState)
    return window.windowAPI.updates.onChange(setState)
  }, [])
  return state
}
