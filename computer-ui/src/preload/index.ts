import { contextBridge, ipcRenderer, webUtils } from 'electron'

const userName = decodeURIComponent(
  process.argv.find((a) => a.startsWith('--steadesk-user='))?.split('=')[1] ?? ''
)

export type ThemeMode = 'system' | 'light' | 'dark'
export type MenuCommand =
  | 'new-task'
  | 'search'
  | 'settings'
  | 'toggle-sidebar'
  | 'connectors'
  | 'stop'
  | 'pause'

export interface UpdateState {
  version: string
  phase: 'off' | 'idle' | 'checking' | 'current' | 'downloading' | 'ready' | 'failed'
  next?: string
}

export type BackendStatus = 'starting' | 'ready' | 'failed'

export interface BackendInfo {
  baseUrl: string
  wsUrl: string
  token: string | null
  status: BackendStatus
  mode: 'managed' | 'external'
  error?: string
  logPath?: string
}

const windowAPI = {
  userName,
  platform: process.platform as NodeJS.Platform,
  close: () => ipcRenderer.invoke('window:close'),
  minimize: () => ipcRenderer.invoke('window:minimize'),
  maximize: () => ipcRenderer.invoke('window:maximize'),
  isMaximized: () => ipcRenderer.invoke('window:is-maximized'),
  spotlight: () => ipcRenderer.invoke('window:spotlight'),
  setTheme: (mode: ThemeMode, resolved: 'dark' | 'light') =>
    ipcRenderer.invoke('window:set-theme', mode, resolved),
  /** Bring the window forward (a notification was clicked). */
  focusWindow: (): Promise<void> => ipcRenderer.invoke('window:focus'),
  /** macOS: bounce the Dock icon once. Windows: flash the taskbar button. */
  requestAttention: (): Promise<void> => ipcRenderer.invoke('window:attention'),
  /** Commands from the application menu and its shortcuts. */
  onMenuCommand: (callback: (command: MenuCommand) => void) => {
    const listener = (_e: Electron.IpcRendererEvent, command: MenuCommand): void =>
      callback(command)
    ipcRenderer.on('menu:command', listener)
    return () => {
      ipcRenderer.removeListener('menu:command', listener)
    }
  },
  /** Keeps the always-on-top bar and the global stop shortcut in step with the task. */
  setTaskState: (state: { phase: string; query: string; detail: string }): void =>
    ipcRenderer.send('task:state', state),
  /** Where a chosen or dropped file is on disk; '' for pasted pictures. */
  pathForFile: (file: File): string => webUtils.getPathForFile(file),
  getBackendInfo: (): Promise<BackendInfo> => ipcRenderer.invoke('backend:info'),
  restartBackend: (): Promise<BackendInfo> => ipcRenderer.invoke('backend:restart'),
  onBackendStatus: (callback: (info: BackendInfo) => void) => {
    const listener = (_e: Electron.IpcRendererEvent, info: BackendInfo): void => callback(info)
    ipcRenderer.on('backend:status', listener)
    return () => {
      ipcRenderer.removeListener('backend:status', listener)
    }
  },
  updates: {
    get: (): Promise<UpdateState> => ipcRenderer.invoke('updates:get'),
    check: (): Promise<void> => ipcRenderer.invoke('updates:check'),
    /** Restarts into a downloaded update. */
    install: (): Promise<void> => ipcRenderer.invoke('updates:install'),
    onChange: (callback: (state: UpdateState) => void) => {
      const listener = (_e: Electron.IpcRendererEvent, state: UpdateState): void => callback(state)
      ipcRenderer.on('updates:state', listener)
      return () => {
        ipcRenderer.removeListener('updates:state', listener)
      }
    }
  },
  /** Opens an `x-apple.systempreferences:` URL; main refuses anything else. */
  openSystemSettings: (url: string): Promise<boolean> => ipcRenderer.invoke('system:open-settings', url),
  onSpotlightQuery: (callback: (query: string) => void) => {
    ipcRenderer.on('spotlight:query', (_e, query: string) => callback(query))
    return () => {
      ipcRenderer.removeAllListeners('spotlight:query')
    }
  }
}

if (process.contextIsolated) {
  try {
    contextBridge.exposeInMainWorld('windowAPI', windowAPI)
  } catch (error) {
    console.error(error)
  }
} else {
  // @ts-expect-error -- the Window typing is in the .d.ts, which the node tsconfig skips (same name as this file)
  window.windowAPI = windowAPI
}
