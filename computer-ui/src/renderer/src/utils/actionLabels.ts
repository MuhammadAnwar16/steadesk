import type { AgentAction } from '../types'

function extractDomain(url: unknown): string {
  if (typeof url !== 'string') return 'page'
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return 'page'
  }
}

const desktopLabels: Record<string, string> = {
  click: 'Clicking',
  type: 'Typing',
  scroll: 'Scrolling',
  drag: 'Dragging',
  move: 'Moving cursor',
  hold_key: 'Holding key',
  wait: 'Waiting',
  multi_select: 'Selecting elements',
  multi_edit: 'Editing fields',
  screenshot: 'Taking screenshot'
}

const browserLabels: Record<string, string> = {
  start: 'Opening browser',
  stop: 'Closing browser',
  go_back: 'Going back',
  snapshot: 'Scanning page',
  screenshot: 'Taking screenshot',
  click: 'Clicking',
  type: 'Typing',
  hover: 'Hovering',
  select_option: 'Selecting option',
  scroll_to: 'Scrolling',
  tabs: 'Checking tabs',
  open_tab: 'Opening new tab',
  focus_tab: 'Switching tab',
  close_tab: 'Closing tab',
  evaluate: 'Running script',
  wait: 'Waiting',
  pdf: 'Saving PDF'
}

const memoryLabels: Record<string, string> = {
  view: 'Checking memory',
  read: 'Reading memory',
  write: 'Saving to memory',
  update: 'Updating memory',
  delete: 'Deleting memory'
}

const appLabels: Record<string, string> = {
  launch: 'Launching',
  resize: 'Resizing window',
  switch: 'Switching to'
}

export function getActionLabel(action: AgentAction): string | null {
  const { name, params } = action
  const sub = params.action as string | undefined

  if (name === 'done') return null

  if (name === 'desktop') {
    if (sub === 'shortcut') return `Pressing ${params.text ?? 'shortcut'}`
    return desktopLabels[sub ?? ''] ?? 'Using desktop'
  }

  if (name === 'browser') {
    if (sub === 'navigate') return `Navigating to ${extractDomain(params.url)}`
    if (sub === 'press_key') return `Pressing ${params.key ?? 'key'}`
    return browserLabels[sub ?? ''] ?? 'Using browser'
  }

  if (name === 'shell') return 'Running command'

  if (name === 'app') {
    const mode = params.mode as string | undefined
    const appName = params.name as string | undefined
    if (mode === 'launch') return `Launching ${appName ?? 'app'}`
    if (mode === 'switch') return `Switching to ${appName ?? 'app'}`
    return appLabels[mode ?? ''] ?? 'Managing app'
  }

  if (name === 'memory') {
    const mode = params.mode as string | undefined
    return memoryLabels[mode ?? ''] ?? 'Using memory'
  }

  if (name === 'scrape') return 'Scraping page'

  return `Using ${name}`
}

export interface ActionDescription {
  /** What happened, in the past tense */
  verb: string
  /** The specific thing it happened to */
  detail?: string
  /** The detail is code (a command, a key combination) */
  mono?: boolean
}

const desktopVerbs: Record<string, string> = {
  click: 'Clicked',
  type: 'Typed',
  scroll: 'Scrolled',
  drag: 'Dragged',
  move: 'Moved the pointer',
  shortcut: 'Pressed',
  hold_key: 'Held',
  wait: 'Waited',
  multi_select: 'Selected several items',
  multi_edit: 'Filled in several fields',
  screenshot: 'Looked at the screen'
}

const browserVerbs: Record<string, string> = {
  start: 'Opened the browser',
  stop: 'Closed the browser',
  status: 'Checked the browser',
  navigate: 'Opened',
  go_back: 'Went back a page',
  snapshot: 'Read the page',
  screenshot: 'Looked at the page',
  click: 'Clicked on the page',
  type: 'Typed',
  hover: 'Pointed at an item',
  select_option: 'Chose',
  press_key: 'Pressed',
  scroll_to: 'Scrolled the page',
  tabs: 'Checked the open tabs',
  open_tab: 'Opened a tab',
  focus_tab: 'Switched tab',
  close_tab: 'Closed a tab',
  evaluate: 'Ran a script on the page',
  wait: 'Waited for the page',
  pdf: 'Saved the page as a PDF',
  dialog: 'Prepared for a page dialog',
  upload: 'Uploaded',
  console: 'Read the page console',
  drag: 'Dragged an item on the page',
  fill: 'Filled in a form',
  resize: 'Resized the page'
}

const memoryVerbs: Record<string, string> = {
  view: 'Checked its notes',
  read: 'Read a note',
  write: 'Saved a note',
  update: 'Updated a note',
  delete: 'Deleted a note'
}

const appVerbs: Record<string, string> = {
  launch: 'Opened',
  switch: 'Switched to',
  resize: 'Resized a window'
}

const fileVerbs: Record<string, string> = {
  move: 'Moved',
  copy: 'Copied',
  trash: 'Moved to the Trash:',
  make_folder: 'Made folder',
  write: 'Wrote'
}

function str(value: unknown): string | undefined {
  if (Array.isArray(value))
    return value.filter((v) => typeof v === 'string').join(', ') || undefined
  if (typeof value !== 'string') return undefined
  return value.replace(/\s+/g, ' ').trim() || undefined
}

const quoted = (value: unknown): string | undefined => {
  const text = str(value)
  return text && `\u201c${text}\u201d`
}

/** Activity row for a finished step: "Ran `ls ~/Downloads`". Null for `done`, which isn't shown. */
export function describeAction({ name, params: raw }: AgentAction): ActionDescription | null {
  const params = raw ?? {}
  const sub = str(params.action) ?? ''
  const mode = str(params.mode) ?? ''

  switch (name) {
    case 'files': {
      const items = (Array.isArray(params.items) ? params.items : []) as { path?: unknown }[]
      const first = str(items[0]?.path)?.split(/[\\/]/).pop()
      return {
        verb: fileVerbs[sub] ?? 'Changed',
        detail: items.length > 1 ? `${items.length} files` : (first ?? 'a file')
      }
    }
    case 'done':
      return null
    case 'shell':
      return {
        verb: 'Ran',
        detail: str(params.command) ?? 'a command',
        mono: !!str(params.command)
      }
    case 'desktop': {
      const verb = desktopVerbs[sub] ?? 'Used the desktop'
      if (sub === 'click') return { verb, detail: str(params.target) }
      if (sub === 'type') return { verb, detail: quoted(params.text) }
      if (sub === 'scroll') return { verb, detail: str(params.scroll_direction) }
      if (sub === 'shortcut' || sub === 'hold_key')
        return { verb, detail: str(params.text) ?? 'a key', mono: !!str(params.text) }
      if (sub === 'wait' && typeof params.duration === 'number')
        return { verb, detail: `${params.duration}s` }
      return { verb }
    }
    case 'browser': {
      const verb = browserVerbs[sub] ?? 'Used the browser'
      if (sub === 'navigate') return { verb, detail: extractDomain(params.url) }
      if (sub === 'open_tab' && params.url) return { verb, detail: extractDomain(params.url) }
      if (sub === 'type') return { verb, detail: quoted(params.text) }
      if (sub === 'press_key') return { verb, detail: str(params.key) ?? 'a key', mono: true }
      if (sub === 'select_option') return { verb, detail: str(params.values) ?? 'an option' }
      if (sub === 'upload') return { verb, detail: str(params.paths) ?? 'a file' }
      return { verb }
    }
    case 'app': {
      const verb = appVerbs[mode] ?? 'Managed an app'
      return mode === 'launch' || mode === 'switch'
        ? { verb, detail: str(params.name) ?? 'an app' }
        : { verb }
    }
    case 'memory':
      return { verb: memoryVerbs[mode] ?? 'Used its notes', detail: str(params.path) }
    case 'web_search':
      return { verb: 'Searched the web for', detail: quoted(params.query) ?? 'an answer' }
    case 'web_fetch':
    case 'scrape':
      return { verb: 'Read', detail: params.url ? extractDomain(params.url) : 'a web page' }
    case 'excel':
      return {
        verb: 'Worked in Excel',
        detail: str(params.file_path)?.split(/[\\/]/).pop() ?? str(params.name_or_path)
      }
  }

  // Connector tools are named "<connector>__<tool>"
  const [connector, tool] = name.split('__')
  const words = (s: string): string => s.replace(/[_-]+/g, ' ')
  return tool
    ? {
        verb: `Used ${connector[0]?.toUpperCase() ?? ''}${connector.slice(1)}`,
        detail: words(tool)
      }
    : { verb: 'Used', detail: words(name) }
}
