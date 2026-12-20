interface BarState {
  phase: 'idle' | 'working' | 'waiting' | 'paused' | 'stopping'
  query: string
  detail: string
}

declare global {
  interface Window {
    barAPI: {
      platform: string
      getState: () => Promise<BarState>
      onState: (callback: (state: BarState) => void) => void
      send: (command: 'stop' | 'pause' | 'show') => void
    }
  }
}

export {}
