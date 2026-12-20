import { useState, type Ref } from 'react'
import {
  Bookmark,
  Cable,
  History,
  MoreHorizontal,
  PanelLeft,
  Pencil,
  Search,
  Settings,
  SquarePen,
  Trash2,
  X
} from 'lucide-react'
import type { SessionMeta } from '../types'
import { useChatSearch } from '../hooks/useChatSearch'
import { IS_MAC, shortcut } from '../utils/platform'
import { groupSessions, sessionCost, sessionTooltip } from '../utils/sessions'
import Menu from './Menu'

/** What the running task is doing, shown on its chat */
export interface RunningChat {
  sessionId: string | null
  waiting: boolean
}

interface RowProps {
  session: SessionMeta
  active: boolean
  state: 'working' | 'waiting' | null
  /** Where the search text was found in it */
  snippet?: string
  onOpen: () => void
  onRename: (title: string) => void
  onDelete: () => void
}

function ChatRow({ session, active, state, snippet, onOpen, onRename, onDelete }: RowProps) {
  const [menuOpen, setMenuOpen] = useState(false)
  const [draft, setDraft] = useState<string | null>(null)
  const cost = sessionCost(session)

  const commit = (): void => {
    const title = draft?.trim()
    if (title && title !== session.title) onRename(title)
    setDraft(null)
  }

  if (draft !== null) {
    return (
      <li className="chat-row">
        <input
          className="field"
          aria-label="Chat name"
          value={draft}
          autoFocus
          onFocus={(e) => e.target.select()}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === 'Enter') commit()
            if (e.key === 'Escape') setDraft(null)
          }}
        />
      </li>
    )
  }

  return (
    <li
      className={`chat-row${active ? ' chat-row-active' : ''}${menuOpen ? ' chat-row-menu' : ''}${snippet ? ' chat-row-found' : ''}`}
    >
      <button
        type="button"
        className="chat-open"
        title={sessionTooltip(session)}
        aria-current={active ? 'page' : undefined}
        onClick={onOpen}
        onDoubleClick={() => setDraft(session.title)}
      >
        {state && (
          <span className={`lamp lamp-${state}`}>
            <span className="sr-only">{state === 'waiting' ? 'Needs you: ' : 'Working: '}</span>
          </span>
        )}
        <span className="truncate">{session.title}</span>
        {cost && !snippet && <span className="chat-cost tabular">{cost}</span>}
        {snippet && <span className="chat-snippet truncate">{snippet}</span>}
      </button>
      <Menu
        label={`Options for ${session.title}`}
        onOpenChange={setMenuOpen}
        items={[
          { label: 'Rename', icon: Pencil, onSelect: () => setDraft(session.title) },
          { label: 'Delete', icon: Trash2, danger: true, onSelect: onDelete }
        ]}
        trigger={(props) => (
          <button
            type="button"
            className="icon-btn chat-more"
            title="Options"
            aria-label={`Options for ${session.title}`}
            {...props}
          >
            <MoreHorizontal size={15} />
          </button>
        )}
      />
    </li>
  )
}

export type Page = 'chat' | 'saved' | 'activity' | 'connectors'

const PAGES = [
  { id: 'saved', label: 'Saved tasks', icon: Bookmark },
  { id: 'activity', label: 'Activity', icon: History },
  { id: 'connectors', label: 'Connectors', icon: Cable }
] as const

interface Props {
  view: Page
  sessions: SessionMeta[]
  activeId: string | null
  running: RunningChat | null
  search: string
  onSearch: (text: string) => void
  searchRef: Ref<HTMLInputElement>
  onNewTask: () => void
  onPage: (page: Page) => void
  onSettings: () => void
  onCollapse: () => void
  onOpen: (id: string) => void
  onRename: (id: string, title: string) => void
  onDelete: (session: SessionMeta) => void
}

export default function Sidebar(props: Props) {
  const { view, sessions, activeId, running, search, onSearch, searchRef } = props
  const found = useChatSearch(search)
  const groups = groupSessions(sessions, search, undefined, found)

  return (
    <aside className="sidebar" aria-label="Sidebar">
      <div className="sidebar-top drag">
        {/* On macOS the traffic lights sit here */}
        {!IS_MAC && <span className="sidebar-brand">Steadesk</span>}
        <button
          type="button"
          className="icon-btn"
          onClick={props.onCollapse}
          title={`Hide sidebar (${shortcut('mod+b')})`}
          aria-label="Hide sidebar"
        >
          <PanelLeft size={16} />
        </button>
      </div>

      <nav className="sidebar-nav">
        <button
          type="button"
          className="side-row"
          onClick={props.onNewTask}
          aria-current={view === 'chat' && !activeId ? 'page' : undefined}
        >
          <SquarePen size={15} />
          <span>New task</span>
          <span className="shortcut" aria-hidden>
            {shortcut('mod+n')}
          </span>
        </button>
        {PAGES.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            className="side-row"
            onClick={() => props.onPage(id)}
            aria-current={view === id ? 'page' : undefined}
          >
            <Icon size={15} />
            <span>{label}</span>
          </button>
        ))}
      </nav>

      <div className="sidebar-search">
        <Search size={13} />
        <input
          ref={searchRef}
          className="field"
          value={search}
          onChange={(e) => onSearch(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== 'Escape') return
            if (search) onSearch('')
            else e.currentTarget.blur()
          }}
          placeholder="Search chats"
          aria-label="Search chats"
          spellCheck={false}
        />
        {search && (
          <button
            type="button"
            className="icon-btn"
            aria-label="Clear search"
            onClick={() => onSearch('')}
          >
            <X size={12} />
          </button>
        )}
      </div>

      <div className="chat-list">
        {groups.map((group) => (
          <section key={group.label} aria-label={group.label}>
            <h2 className="chat-group">{group.label}</h2>
            <ul>
              {group.sessions.map((s) => (
                <ChatRow
                  key={s.id}
                  session={s}
                  active={view === 'chat' && s.id === activeId}
                  state={
                    running?.sessionId === s.id ? (running.waiting ? 'waiting' : 'working') : null
                  }
                  snippet={found.get(s.id)}
                  onOpen={() => props.onOpen(s.id)}
                  onRename={(title) => props.onRename(s.id, title)}
                  onDelete={() => props.onDelete(s)}
                />
              ))}
            </ul>
          </section>
        ))}
        {groups.length === 0 && (
          <p className="chat-empty">
            {search ? `No chats match “${search}”.` : 'Your chats will appear here.'}
          </p>
        )}
      </div>

      <div className="sidebar-foot">
        <button type="button" className="side-row" onClick={props.onSettings}>
          <Settings size={15} />
          <span>Settings</span>
          <span className="shortcut" aria-hidden>
            {shortcut('mod+,')}
          </span>
        </button>
      </div>
    </aside>
  )
}
