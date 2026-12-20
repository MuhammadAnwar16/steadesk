import { useEffect, useRef, type ReactNode } from 'react'

interface Props {
  label: string
  className?: string
  onClose: () => void
  children: ReactNode
}

/**
 * Modal built on the native <dialog>, which keeps focus inside, closes on Escape
 * and returns focus to where it was. Clicking outside closes it too.
 */
export default function Dialog({ label, className = '', onClose, children }: Props) {
  const ref = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const dialog = ref.current
    dialog?.showModal()
    return () => dialog?.close()
  }, [])

  return (
    <dialog
      ref={ref}
      className="scrim"
      aria-label={label}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div className={`dialog ${className}`}>{children}</div>
    </dialog>
  )
}
