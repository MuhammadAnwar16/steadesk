import { app, BrowserWindow, globalShortcut, ipcMain, screen } from 'electron'
import { join } from 'path'
import { is } from '@electron-toolkit/utils'

/** What the running task is doing, as the main window reports it. */
export interface TaskState {
  phase: 'idle' | 'working' | 'waiting' | 'paused' | 'stopping'
  /** The task, in the user's words */
  query: string
  /** The latest step, or why it paused */
  detail: string
}

type Command = 'stop' | 'pause'

const STOP_KEY = 'CommandOrControl+Shift+.'
const WIDTH = 400
const HEIGHT = 64
const MARGIN = 14

const IDLE: TaskState = { phase: 'idle', query: '', detail: '' }

function readState(value: unknown): TaskState {
  const v = (value ?? {}) as Partial<TaskState>
  const phases = ['working', 'waiting', 'paused', 'stopping']
  if (!phases.includes(String(v.phase))) return IDLE
  return {
    phase: v.phase!,
    query: String(v.query ?? '').slice(0, 200),
    detail: String(v.detail ?? '').slice(0, 200)
  }
}

/**
 * The small bar that stays on top while Steadesk works in other apps, and the
 * stop shortcut that works everywhere. Both exist only while a task runs.
 *
 * The bar never takes the focus (typing must reach the app being worked in) and
 * asks the system to leave it out of screenshots.
 */
export function setupControlBar(
  main: () => BrowserWindow | null,
  send: (command: Command) => void,
  showMain: () => void
): { update: () => void; close: () => void } {
  let state = IDLE
  let bar: BrowserWindow | null = null

  const create = (): BrowserWindow => {
    const { x, y, width, height } = screen.getPrimaryDisplay().workArea
    const win = new BrowserWindow({
      width: WIDTH,
      height: HEIGHT,
      x: x + width - WIDTH - MARGIN,
      y: y + height - HEIGHT - MARGIN,
      ...(process.platform === 'darwin' ? { type: 'panel' } : {}),
      frame: false,
      transparent: true,
      hasShadow: false,
      resizable: false,
      minimizable: false,
      maximizable: false,
      fullscreenable: false,
      focusable: false,
      alwaysOnTop: true,
      skipTaskbar: true,
      show: false,
      title: 'Steadesk controls',
      webPreferences: { sandbox: true, preload: join(__dirname, '../preload/bar.js') }
    })
    win.setAlwaysOnTop(true, 'screen-saver')
    win.setVisibleOnAllWorkspaces(true, {
      visibleOnFullScreen: true,
      skipTransformProcessType: true
    })
    win.setContentProtection(true)
    win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
    win.webContents.on('will-navigate', (e) => e.preventDefault())
    win.on('closed', () => (bar = null))
    if (is.dev && process.env['ELECTRON_RENDERER_URL']) {
      void win.loadURL(`${process.env['ELECTRON_RENDERER_URL']}/bar.html`)
    } else void win.loadFile(join(__dirname, '../renderer/bar.html'))
    return win
  }

  const update = (): void => {
    const active = state.phase !== 'idle'
    if (active && !globalShortcut.isRegistered(STOP_KEY)) {
      globalShortcut.register(STOP_KEY, () => send('stop'))
    } else if (!active && globalShortcut.isRegistered(STOP_KEY)) {
      globalShortcut.unregister(STOP_KEY)
    }

    // In Steadesk itself the chat shows all this already
    const wanted = active && !main()?.isFocused()
    if (wanted && !bar) {
      bar = create()
      bar.once('ready-to-show', update)
    } else if (bar && !bar.webContents.isLoading()) {
      bar.webContents.send('bar:state', state)
      if (wanted) {
        if (!bar.isVisible()) bar.showInactive()
      } else bar.hide()
    }
  }

  const fromMain = (e: Electron.IpcMainEvent | Electron.IpcMainInvokeEvent): boolean =>
    e.sender === main()?.webContents
  ipcMain.on('task:state', (e, value: unknown) => {
    if (!fromMain(e)) return
    state = readState(value)
    update()
  })
  const fromBar = (e: Electron.IpcMainEvent): boolean => !!bar && e.sender === bar.webContents
  ipcMain.handle('bar:state', () => state)
  ipcMain.on('bar:command', (e, command: unknown) => {
    if (!fromBar(e)) return
    if (command === 'stop' || command === 'pause') send(command)
    else if (command === 'show') showMain()
  })
  app.on('browser-window-focus', update)
  app.on('browser-window-blur', update)

  return { update, close: () => bar?.destroy() }
}
