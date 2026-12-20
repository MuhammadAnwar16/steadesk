interface Props<T extends string> {
  options: { value: T; label: string }[]
  value: T
  onChange: (value: T) => void
  /** Id of the element that names the choice */
  labelledBy?: string
  /** Its name, when nothing on screen says it */
  label?: string
}

/** Pick one of a few. Arrow keys move the choice, as in any radio group. */
export default function Segmented<T extends string>({
  options,
  value,
  onChange,
  labelledBy,
  label
}: Props<T>) {
  return (
    <div
      className="segmented"
      role="radiogroup"
      aria-labelledby={labelledBy}
      aria-label={label}
      onKeyDown={(e) => {
        const by = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]
        if (!by) return
        e.preventDefault()
        const at = options.findIndex((o) => o.value === value)
        const next = (at + by + options.length) % options.length
        onChange(options[next].value)
        ;(e.currentTarget.children[next] as HTMLElement).focus()
      }}
    >
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          tabIndex={value === o.value ? 0 : -1}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}
