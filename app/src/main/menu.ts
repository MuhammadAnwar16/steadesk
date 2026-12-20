import { app, Menu, type MenuItemConstructorOptions } from 'electron'
import { is } from '@electron-toolkit/utils'

export type MenuCommand =
  | 'new-task'
  | 'search'
  | 'settings'
  | 'toggle-sidebar'
  | 'connectors'
  | 'stop'

const NAME = 'Steadesk'

/**
 * The application menu. On macOS it fills the menu bar; on Windows it stays
 * hidden (frameless window) and only provides the keyboard shortcuts.
 */
export function buildMenu(send: (command: MenuCommand) => void): void {
  const item = (
    label: string,
    command: MenuCommand,
    accelerator: string
  ): MenuItemConstructorOptions => ({ label, accelerator, click: () => send(command) })

  const settings = item('Settings…', 'settings', 'CommandOrControl+,')
  const isMac = process.platform === 'darwin'

  const template: MenuItemConstructorOptions[] = [
    ...(isMac
      ? [
          {
            label: NAME,
            submenu: [
              { role: 'about', label: `About ${NAME}` },
              { type: 'separator' },
              settings,
              { type: 'separator' },
              { role: 'hide', label: `Hide ${NAME}` },
              { role: 'hideOthers' },
              { role: 'unhide' },
              { type: 'separator' },
              { role: 'quit', label: `Quit ${NAME}` }
            ]
          } as MenuItemConstructorOptions
        ]
      : []),
    {
      label: 'File',
      submenu: [
        item('New Task', 'new-task', 'CommandOrControl+N'),
        item('Search Chats', 'search', 'CommandOrControl+K'),
        item('Stop Task', 'stop', 'CommandOrControl+.'),
        { type: 'separator' },
        ...(isMac ? [] : [settings]),
        { role: 'close' }
      ]
    },
    { role: 'editMenu' },
    {
      label: 'View',
      submenu: [
        item('Toggle Sidebar', 'toggle-sidebar', 'CommandOrControl+B'),
        item('Connectors', 'connectors', 'CommandOrControl+Shift+C'),
        { type: 'separator' },
        { role: 'resetZoom' },
        { role: 'zoomIn' },
        { role: 'zoomOut' },
        { role: 'togglefullscreen' },
        ...(is.dev && !app.isPackaged
          ? [
              { type: 'separator' } as const,
              { role: 'reload' } as const,
              { role: 'toggleDevTools' } as const
            ]
          : [])
      ]
    },
    { role: 'windowMenu' }
  ]
  app.setAboutPanelOptions({ applicationName: NAME, applicationVersion: app.getVersion() })
  Menu.setApplicationMenu(Menu.buildFromTemplate(template))
}
