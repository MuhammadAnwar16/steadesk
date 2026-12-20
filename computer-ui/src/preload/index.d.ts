type BackendStatus = 'starting' | 'ready' | 'failed'

/** Where the backend is and whether it's up (from the main process). */
interface BackendInfo {
  baseUrl: string
  wsUrl: string
  token: string | null
  status: BackendStatus
  /** 'managed' = spawned by Electron; 'external' = STEADESK_BACKEND_URL or fallback to :8000 */
  mode: 'managed' | 'external'
  error?: string
  logPath?: string
}

interface UpdateState {
  version: string
  /** 'off': this build has nowhere to get updates from */
  phase: 'off' | 'idle' | 'checking' | 'current' | 'downloading' | 'ready' | 'failed'
  next?: string
}

type MenuCommand = 'new-task' | 'search' | 'settings' | 'toggle-sidebar' | 'connectors' | 'stop' | 'pause'

declare global {
  interface Window {
    windowAPI: {
      /** OS user name (first letter capitalised), or '' if unavailable */
      userName: string
      /** process.platform of the OS ('darwin', 'win32', …) */
      platform: string
      close: () => Promise<void>
      minimize: () => Promise<void>
      maximize: () => Promise<void>
      isMaximized: () => Promise<boolean>
      spotlight: () => Promise<void>
      /** The chosen mode, and what it resolves to right now */
      setTheme: (mode: 'system' | 'light' | 'dark', resolved: 'dark' | 'light') => Promise<void>
      focusWindow: () => Promise<void>
      /** Dock bounce (macOS) or taskbar flash (Windows) */
      requestAttention: () => Promise<void>
      onMenuCommand: (callback: (command: MenuCommand) => void) => () => void
      setTaskState: (state: { phase: string; query: string; detail: string }) => void
      /** Path on disk of a chosen or dropped file; '' for pasted data */
      pathForFile: (file: File) => string
      getBackendInfo: () => Promise<BackendInfo>
      /** Stop + relaunch the backend (Retry after a failure) */
      restartBackend: () => Promise<BackendInfo>
      onBackendStatus: (callback: (info: BackendInfo) => void) => () => void
      updates: {
        get: () => Promise<UpdateState>
        check: () => Promise<void>
        install: () => Promise<void>
        onChange: (callback: (state: UpdateState) => void) => () => void
      }
      /** Open an x-apple.systempreferences: URL (anything else is refused) */
      openSystemSettings: (url: string) => Promise<boolean>
      onSpotlightQuery: (callback: (query: string) => void) => () => void
    }
  }
}

export {}
