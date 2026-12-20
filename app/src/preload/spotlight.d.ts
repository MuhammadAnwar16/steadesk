declare global {
  interface Window {
    spotlightAPI: {
      submit: (query: string) => Promise<{ ok: boolean }>
      close: () => void
      resize: (height: number) => void
      onFocus: (callback: () => void) => () => void
    }
  }
}

export {}
