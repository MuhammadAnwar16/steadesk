import { useEffect, useRef, useState } from 'react'
import Composer from './Composer'

/** Quick entry, opened from anywhere with a global shortcut. */
export default function SpotlightInput() {
  const [query, setQuery] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const unsubscribe = window.spotlightAPI.onFocus(() => {
      input.current?.focus()
      input.current?.select()
    })
    const onKey = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') window.spotlightAPI.close()
    }
    window.addEventListener('keydown', onKey)
    return () => {
      unsubscribe()
      window.removeEventListener('keydown', onKey)
    }
  }, [])

  // The window is only as tall as the panel
  useEffect(() => {
    if (!box.current) return
    const observer = new ResizeObserver(([entry]) =>
      window.spotlightAPI.resize(entry.borderBoxSize[0].blockSize)
    )
    observer.observe(box.current)
    return () => observer.disconnect()
  }, [])

  const send = async (): Promise<void> => {
    await window.spotlightAPI.submit(query.trim())
    setQuery('')
  }

  return (
    <div ref={box} className="spotlight">
      <Composer
        ref={input}
        value={query}
        onChange={setQuery}
        onSend={() => void send()}
        placeholder="Assign a task or ask anything"
      >
        <span className="spotlight-hint">
          <kbd>Esc</kbd> to close
        </span>
      </Composer>
    </div>
  )
}
