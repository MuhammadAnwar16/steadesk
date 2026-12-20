import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type RefObject
} from 'react'
import { createPortal } from 'react-dom'
import { Check, type LucideIcon } from 'lucide-react'

export interface MenuItem {
  label: string
  /** Second line explaining the choice */
  hint?: string
  icon?: LucideIcon
  /** Set (true or false) when the menu picks one value */
  checked?: boolean
  danger?: boolean
  onSelect: () => void
}

interface TriggerProps {
  ref: RefObject<HTMLButtonElement | null>
  onClick: () => void
  'aria-expanded': boolean
  'aria-haspopup': 'menu' | 'dialog'
}

interface Props {
  /** Accessible name, and the visible heading when `heading` is set */
  label: string
  heading?: boolean
  items?: MenuItem[]
  /** Read-only content instead of items */
  children?: ReactNode
  trigger: (props: TriggerProps) => ReactNode
  onOpenChange?: (open: boolean) => void
}

const GAP = 6
const EDGE = 8

/**
 * A button with a pop-up menu. Opens above the button when there is room there
 * or little below. Arrow keys, Home/End and typing a letter move between items;
 * Escape closes it and gives focus back.
 */
export default function Menu({ label, heading, items, children, trigger, onOpenChange }: Props) {
  const [open, setOpen] = useState(false)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)

  const change = (next: boolean): void => {
    setOpen(next)
    onOpenChange?.(next)
  }
  const close = (): void => {
    change(false)
    buttonRef.current?.focus()
  }

  // Place it, then focus the current choice
  useLayoutEffect(() => {
    const menu = menuRef.current
    const anchor = buttonRef.current?.getBoundingClientRect()
    if (!open || !menu || !anchor) return
    const { offsetWidth: w, offsetHeight: h } = menu
    const below = window.innerHeight - anchor.bottom - GAP
    const top = below >= h + EDGE ? anchor.bottom + GAP : anchor.top - GAP - h
    menu.style.top = `${Math.max(EDGE, Math.min(top, window.innerHeight - h - EDGE))}px`
    menu.style.left = `${Math.max(EDGE, Math.min(anchor.left, window.innerWidth - w - EDGE))}px`
    const target =
      menu.querySelector<HTMLElement>('[aria-checked="true"]') ??
      menu.querySelector<HTMLElement>('.menu-item') ??
      menu
    target.focus({ preventScroll: true })
  }, [open])

  useEffect(() => {
    if (!open) return
    const dismiss = (e: Event): void => {
      const t = e.target as Node
      if (menuRef.current?.contains(t) || buttonRef.current?.contains(t)) return
      change(false)
    }
    const hide = (): void => change(false)
    document.addEventListener('pointerdown', dismiss)
    window.addEventListener('resize', hide)
    window.addEventListener('blur', hide)
    return () => {
      document.removeEventListener('pointerdown', dismiss)
      window.removeEventListener('resize', hide)
      window.removeEventListener('blur', hide)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  const onKeyDown = (e: KeyboardEvent): void => {
    const all = [...(menuRef.current?.querySelectorAll<HTMLElement>('.menu-item') ?? [])]
    const at = all.indexOf(document.activeElement as HTMLElement)
    const focus = (i: number): void => all[(i + all.length) % all.length]?.focus()
    if (e.key === 'Escape') close()
    else if (e.key === 'Tab') close()
    else if (e.key === 'ArrowDown') focus(at + 1)
    else if (e.key === 'ArrowUp') focus(at < 0 ? -1 : at - 1)
    else if (e.key === 'Home') focus(0)
    else if (e.key === 'End') focus(-1)
    else if (e.key.length === 1 && e.key !== ' ' && !e.metaKey && !e.ctrlKey) {
      const order = [...all.slice(at + 1), ...all.slice(0, at + 1)]
      order.find((el) => el.textContent?.toLowerCase().startsWith(e.key.toLowerCase()))?.focus()
    } else return
    e.preventDefault()
    e.stopPropagation()
  }

  return (
    <>
      {trigger({
        ref: buttonRef,
        onClick: () => change(!open),
        'aria-expanded': open,
        'aria-haspopup': items ? 'menu' : 'dialog'
      })}
      {open &&
        createPortal(
          <div
            ref={menuRef}
            className="menu no-drag"
            role={items ? 'menu' : 'dialog'}
            aria-label={label}
            tabIndex={-1}
            onKeyDown={onKeyDown}
          >
            {heading && <div className="menu-label">{label}</div>}
            {items?.map((item) => (
              <button
                key={item.label}
                type="button"
                role={item.checked === undefined ? 'menuitem' : 'menuitemradio'}
                aria-checked={item.checked}
                tabIndex={-1}
                className={`menu-item${item.danger ? ' menu-item-danger' : ''}`}
                onPointerEnter={(e) => e.currentTarget.focus()}
                onClick={() => {
                  close()
                  item.onSelect()
                }}
              >
                {item.icon && <item.icon size={14} />}
                <span>
                  {item.label}
                  {item.hint && <small>{item.hint}</small>}
                </span>
                {item.checked && <Check size={14} className="menu-check" />}
              </button>
            ))}
            {children}
          </div>,
          document.body
        )}
    </>
  )
}
