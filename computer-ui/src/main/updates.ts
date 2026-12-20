import { app, ipcMain, type BrowserWindow } from 'electron'
import { existsSync } from 'fs'
import { join } from 'path'
import { autoUpdater } from 'electron-updater'

export interface UpdateState {
  version: string
  /** 'off': this build has nowhere to get updates from */
  phase: 'off' | 'idle' | 'checking' | 'current' | 'downloading' | 'ready' | 'failed'
  next?: string
}

const CHECK_MS = 6 * 60 * 60 * 1000

/**
 * Looks for a new version at launch and every six hours, and downloads it. It is
 * installed when you quit, or when you press Restart; never in the middle of a
 * task. The feed address is written into the app when it is packaged (see
 * STEADESK_UPDATE_URL in scripts/dist.mjs). macOS only accepts an update signed by
 * the same developer; an unsigned Windows build checks no signature, only that the
 * file matches the feed, so don't give unsigned builds an address.
 */
export function setupUpdates(getWindow: () => BrowserWindow | null): void {
  const feed = app.isPackaged && existsSync(join(process.resourcesPath, 'app-update.yml'))
  let state: UpdateState = { version: app.getVersion(), phase: feed ? 'idle' : 'off' }
  const set = (change: Partial<UpdateState>): void => {
    state = { ...state, ...change }
    getWindow()?.webContents.send('updates:state', state)
  }
  const check = async (): Promise<void> => {
    if (!feed || ['checking', 'downloading', 'ready'].includes(state.phase)) return
    await autoUpdater.checkForUpdates().catch(() => {}) // reported by the 'error' event
  }

  ipcMain.handle('updates:get', () => state)
  ipcMain.handle('updates:check', check)
  ipcMain.handle('updates:install', () => {
    if (state.phase === 'ready') autoUpdater.quitAndInstall()
  })
  if (!feed) return

  autoUpdater.autoDownload = true
  autoUpdater.autoInstallOnAppQuit = true
  autoUpdater.logger = null
  autoUpdater.on('checking-for-update', () => set({ phase: 'checking' }))
  autoUpdater.on('update-not-available', () => set({ phase: 'current' }))
  autoUpdater.on('update-available', (u) => set({ phase: 'downloading', next: u.version }))
  autoUpdater.on('update-downloaded', (u) => set({ phase: 'ready', next: u.version }))
  autoUpdater.on('error', (e) => {
    console.error('[updates]', e.message)
    set({ phase: 'failed' })
  })
  void check()
  setInterval(() => void check(), CHECK_MS)
}
