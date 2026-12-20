import { contextBridge, ipcRenderer } from 'electron'

contextBridge.exposeInMainWorld('barAPI', {
  platform: process.platform,
  getState: () => ipcRenderer.invoke('bar:state'),
  onState: (callback: (state: unknown) => void) => {
    ipcRenderer.on('bar:state', (_e, state: unknown) => callback(state))
  },
  send: (command: 'stop' | 'pause' | 'show') => ipcRenderer.send('bar:command', command)
})
