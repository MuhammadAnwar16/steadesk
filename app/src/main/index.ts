import { app, shell, BrowserWindow, ipcMain, globalShortcut, screen, nativeTheme } from 'electron'
import { userInfo } from 'os'
import { join } from 'path'
import { electronApp, optimizer, is } from '@electron-toolkit/utils'
import {
  getBackendInfo,
  startBackend,
  stopBackend,
  killBackendSync,
  isBackendRunning
} from './backend'
import { setupControlBar } from './controlBar'
import { buildMenu } from './menu'
import { copyLegacySettings } from './migrate'
import { setupUpdates } from './updates'
import { loadWindowState, trackWindowState } from './windowState'

copyLegacySettings(app.getPath('userData'))

const IS_MAC = process.platform === 'darwin'
const IS_WIN = process.platform === 'win32'
const ICON = join(__dirname, '../../resources/icon.png')

// Only the sidebar is translucent. On macOS the window is always transparent so
// its vibrancy shows there; on Windows the acrylic shows in dark mode only.
const LIGHT_BG = IS_MAC ? '#00000000' : '#ebf0ed'
const DARK_BG = '#00000000'

/** Links come from model output, so only ever hand ordinary web links to the OS. */
function openLink(url: string): void {
  if (/^(https?|mailto):/i.test(url)) void shell.openExternal(url)
}

let mainWindow: BrowserWindow
let quitting = false
let spotlightWindow: BrowserWindow | null = null

// ─── Base options shared by both windows ─────────────────────────────────────

/** OS login name with the first letter capitalised, or '' if unavailable. */
function getUserName(): string {
  try {
    const name = (process.env['STEADESK_USER_NAME'] || userInfo().username).trim()
    return name ? name.charAt(0).toUpperCase() + name.slice(1) : ''
  } catch {
    return ''
  }
}

const BASE_WEB_PREFS: Electron.WebPreferences = {
  sandbox: true
}

// ─── Main Window ─────────────────────────────────────────────────────────────

function createWindow(): void {
  const windowState = loadWindowState()
  const baseOpts: Electron.BrowserWindowConstructorOptions = {
    ...windowState.bounds,
    minWidth: 680,
    minHeight: 480,
    show: false,
    autoHideMenuBar: true,
    ...(IS_MAC ? {} : { icon: ICON }),
    webPreferences: {
      ...BASE_WEB_PREFS,
      preload: join(__dirname, '../preload/index.js'),
      // A sandboxed preload can't ask the OS itself
      additionalArguments: [`--steadesk-user=${encodeURIComponent(getUserName())}`]
    }
  }

  if (IS_WIN) {
    mainWindow = new BrowserWindow({
      ...baseOpts,
      frame: false,
      backgroundColor: '#ededed',
      backgroundMaterial: 'acrylic'
    })
  } else if (IS_MAC) {
    // Native traffic lights inset into our 36px titlebar; vibrancy behind the page.
    // The vibrancy material follows nativeTheme.themeSource (set in window:set-theme),
    // so the dark theme gets the dark material instead of compositing over white.
    mainWindow = new BrowserWindow({
      ...baseOpts,
      titleBarStyle: 'hiddenInset',
      trafficLightPosition: { x: 16, y: 15 },
      vibrancy: 'sidebar',
      visualEffectState: 'followWindow',
      backgroundColor: LIGHT_BG // the renderer calls window:set-theme on load
    })
  } else {
    mainWindow = new BrowserWindow({
      ...baseOpts,
      frame: false,
      transparent: true,
      backgroundColor: '#00000000'
    })
  }

  mainWindow.on('ready-to-show', () => {
    if (windowState.maximized) mainWindow.maximize()
    mainWindow.show()
  })

  mainWindow.webContents.setWindowOpenHandler((details) => {
    openLink(details.url)
    return { action: 'deny' }
  })
  // The window only ever shows the app itself.
  mainWindow.webContents.on('will-navigate', (e, url) => {
    if (url === mainWindow.webContents.getURL()) return // reload
    e.preventDefault()
    openLink(url)
  })
  trackWindowState(mainWindow)

  // macOS apps stay open without a window. Hiding it keeps the running task and
  // its approval requests; the Dock icon brings it back.
  mainWindow.on('close', (e) => {
    if (!IS_MAC || quitting) return
    e.preventDefault()
    if (mainWindow.isFullScreen()) {
      mainWindow.once('leave-full-screen', () => mainWindow.hide())
      mainWindow.setFullScreen(false)
    } else mainWindow.hide()
  })

  if (is.dev && process.env['ELECTRON_RENDERER_URL']) {
    mainWindow.loadURL(process.env['ELECTRON_RENDERER_URL'])
  } else {
    mainWindow.loadFile(join(__dirname, '../renderer/index.html'))
  }
}

// ─── Spotlight Window ────────────────────────────────────────────────────────

function createSpotlightWindow(): void {
  // Reuse existing window if possible
  if (spotlightWindow && !spotlightWindow.isDestroyed()) {
    spotlightWindow.show()
    spotlightWindow.focus()
    spotlightWindow.webContents.send('spotlight:focus')
    return
  }

  const { width: screenW, height: screenH } = screen.getPrimaryDisplay().workAreaSize
  const winW = 720
  const winH = 190

  spotlightWindow = new BrowserWindow({
    width: winW,
    height: winH,
    x: Math.round((screenW - winW) / 2),
    y: Math.round(screenH * 0.35),
    frame: false,
    transparent: true,
    resizable: false,
    movable: true,
    alwaysOnTop: true,
    skipTaskbar: true,
    show: false,
    hasShadow: false,
    focusable: true,
    webPreferences: {
      ...BASE_WEB_PREFS,
      preload: join(__dirname, '../preload/spotlight.js')
    }
  })

  if (is.dev && process.env['ELECTRON_RENDERER_URL']) {
    // electron-vite serves multi-page apps at /spotlight.html
    spotlightWindow.loadURL(`${process.env['ELECTRON_RENDERER_URL']}/spotlight.html`)
  } else {
    spotlightWindow.loadFile(join(__dirname, '../renderer/spotlight.html'))
  }

  spotlightWindow.once('ready-to-show', () => {
    spotlightWindow?.show()
    spotlightWindow?.focus()
  })

  // Auto-dismiss when focus is lost
  spotlightWindow.on('blur', () => {
    hideSpotlight()
  })

  spotlightWindow.on('closed', () => {
    spotlightWindow = null
  })
}

function hideSpotlight(): void {
  if (spotlightWindow && !spotlightWindow.isDestroyed()) {
    spotlightWindow.hide()
  }
}

function showSpotlight(): void {
  mainWindow?.minimize()
  createSpotlightWindow()
}

function toggleSpotlight(): void {
  if (spotlightWindow && !spotlightWindow.isDestroyed() && spotlightWindow.isVisible()) {
    hideSpotlight()
    mainWindow?.restore()
    mainWindow?.focus()
  } else {
    showSpotlight()
  }
}

// ─── Window control IPC ─────────────────────────────────────────────────────

ipcMain.handle('window:close', () => mainWindow?.close())
ipcMain.handle('window:minimize', () => mainWindow?.minimize())
ipcMain.handle('window:maximize', () => {
  if (mainWindow?.isMaximized()) mainWindow.unmaximize()
  else mainWindow?.maximize()
})
ipcMain.handle('window:is-maximized', () => mainWindow?.isMaximized() ?? false)

// Trigger spotlight from renderer (the minimize button in CommandLauncher)
ipcMain.handle('window:spotlight', () => {
  showSpotlight()
})

// Theme switching — light: opaque background (no acrylic/vibrancy bleed);
// dark: transparent so the OS material shows. On macOS the native theme is
// switched too, which picks the dark/light vibrancy material.
ipcMain.handle('window:set-theme', (_e, mode: string, resolved: string) => {
  const dark = resolved === 'dark'
  nativeTheme.themeSource = mode === 'dark' || mode === 'light' ? mode : 'system'
  if (!mainWindow || mainWindow.isDestroyed()) return
  mainWindow.setBackgroundColor(dark ? DARK_BG : LIGHT_BG)
})

function showMain(): void {
  if (mainWindow?.isMinimized()) mainWindow.restore()
  mainWindow?.show()
  mainWindow?.focus()
}
ipcMain.handle('window:focus', showMain)
ipcMain.handle('window:attention', () => {
  if (!mainWindow || mainWindow.isFocused()) return
  if (IS_MAC) app.dock?.bounce('informational')
  else mainWindow.flashFrame(true)
})

// ─── Backend process + API token ────────────────────────────────────────────

ipcMain.handle('backend:info', () => getBackendInfo())
ipcMain.handle('backend:restart', async () => {
  await startBackend()
  return getBackendInfo()
})

// ─── System (macOS permissions onboarding) ──────────────────────────────────

ipcMain.handle('system:open-settings', async (_e, url: unknown) => {
  // Only ever open macOS System Settings deep links — never arbitrary URLs.
  if (typeof url !== 'string' || !url.startsWith('x-apple.systempreferences:')) return false
  await shell.openExternal(url)
  return true
})

// ─── Spotlight IPC ──────────────────────────────────────────────────────────

ipcMain.handle('spotlight:submit', (_e, query: string) => {
  hideSpotlight()
  mainWindow?.minimize()
  mainWindow?.webContents.send('spotlight:query', query)
  return { ok: true }
})

ipcMain.on('spotlight:close', () => {
  hideSpotlight()
  mainWindow?.restore()
  mainWindow?.focus()
})

ipcMain.on('spotlight:resize', (_e, height: number) => {
  if (spotlightWindow && !spotlightWindow.isDestroyed()) {
    const [width] = spotlightWindow.getSize()
    const clamped = Math.min(Math.max(Math.round(height), 80), 600)
    spotlightWindow.setSize(width, clamped)
  }
})

// ─── App lifecycle ──────────────────────────────────────────────────────────

app.whenReady().then(() => {
  electronApp.setAppUserModelId('com.steadesk.app')
  // Installed builds carry their own icon; from source macOS would show Electron's.
  if (!app.isPackaged) app.dock?.setIcon(ICON)

  void startBackend()

  app.on('browser-window-created', (_, window) => {
    optimizer.watchWindowShortcuts(window)
  })

  buildMenu((command) => {
    if (!mainWindow || mainWindow.isDestroyed()) return
    mainWindow.show()
    mainWindow.webContents.send('menu:command', command)
  })
  const controls = setupControlBar(
    () => (mainWindow?.isDestroyed() ? null : mainWindow),
    (command) => mainWindow.webContents.send('menu:command', command),
    showMain
  )
  createWindow()
  setupUpdates(() => (mainWindow?.isDestroyed() ? null : mainWindow))
  // Hidden helper windows must not keep the app alive once the main one is gone
  mainWindow.on('closed', () => {
    controls.close()
    spotlightWindow?.destroy()
  })

  // Global shortcut: Ctrl+Shift+Space toggles spotlight
  globalShortcut.register('CommandOrControl+Shift+Space', () => {
    toggleSpotlight()
  })

  app.on('activate', () => {
    if (!mainWindow || mainWindow.isDestroyed()) createWindow()
    else mainWindow.show()
  })
})

// Stop the backend (and its process tree) before quitting: hold the quit until
// it has exited (SIGTERM, SIGKILL after 3s), then quit for real.
let backendStopped = false
app.on('before-quit', (e) => {
  quitting = true
  if (backendStopped || !isBackendRunning()) return
  e.preventDefault()
  stopBackend().finally(() => {
    backendStopped = true
    app.quit()
  })
})

app.on('will-quit', () => {
  globalShortcut.unregisterAll()
  killBackendSync()
})

// Last-resort cleanup so no Python process is orphaned (crash, Ctrl+C in dev).
process.on('exit', () => killBackendSync())
for (const sig of ['SIGINT', 'SIGTERM', 'SIGHUP'] as const) {
  process.on(sig, () => {
    killBackendSync()
    process.exit(0)
  })
}

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit()
})
