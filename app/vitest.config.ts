import { defineConfig } from 'vitest/config'

// Unit tests for pure helpers (renderer utils, the API client, main-process
// helpers). They run in plain Node: anything that touches `window` stubs it.
// The Electron smoke test lives in e2e/ and runs with `npm run test:e2e`.
export default defineConfig({
  test: {
    include: ['src/**/*.test.ts'],
    environment: 'node'
  }
})
