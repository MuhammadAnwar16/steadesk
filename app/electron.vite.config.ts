import { resolve } from 'path'
import { defineConfig } from 'electron-vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  main: {},
  preload: {
    build: {
      rollupOptions: {
        input: {
          index: resolve(__dirname, 'src/preload/index.ts'),
          spotlight: resolve(__dirname, 'src/preload/spotlight.ts'),
          bar: resolve(__dirname, 'src/preload/bar.ts')
        }
      }
    }
  },
  renderer: {
    resolve: {
      alias: {
        '@renderer': resolve('src/renderer/src')
      }
    },
    plugins: [react()],
    build: {
      rollupOptions: {
        input: {
          index: resolve(__dirname, 'src/renderer/index.html'),
          spotlight: resolve(__dirname, 'src/renderer/spotlight.html'),
          bar: resolve(__dirname, 'src/renderer/bar.html')
        }
      }
    }
  }
})
