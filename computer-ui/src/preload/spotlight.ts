import { contextBridge, ipcRenderer } from 'electron'

const spotlightAPI = {
  submit: (query: string) => ipcRenderer.invoke('spotlight:submit', query),
  close: () => ipcRenderer.send('spotlight:close'),
  resize: (height: number) => ipcRenderer.send('spotlight:resize', height),
  onFocus: (callback: () => void) => {
    ipcRenderer.on('spotlight:focus', () => callback())
    return () => {
      ipcRenderer.removeAllListeners('spotlight:focus')
    }
  }
}

if (process.contextIsolated) {
  try {
    contextBridge.exposeInMainWorld('spotlightAPI', spotlightAPI)
  } catch (error) {
    console.error(error)
  }
} else {
  // @ts-expect-error -- the Window typing is in the .d.ts, which the node tsconfig skips (same name as this file)
  window.spotlightAPI = spotlightAPI
}
