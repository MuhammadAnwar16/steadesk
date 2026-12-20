// Builds the bundled Python backend (PyInstaller one-folder app) in ../computer-agent.
// Output: ../computer-agent/dist/steadesk-backend/ — copied into the app by electron-builder (extraResources).
import { spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const backendDir = resolve(process.env.STEADESK_BACKEND_DIR || resolve(root, '..', 'computer-agent'))
const spec = resolve(backendDir, 'steadesk-backend.spec')

if (!existsSync(spec)) {
  console.error(`build:backend: ${spec} not found`)
  process.exit(1)
}

console.log(`build:backend: uv run pyinstaller steadesk-backend.spec --noconfirm (in ${backendDir})`)
const res = spawnSync('uv', ['run', 'pyinstaller', 'steadesk-backend.spec', '--noconfirm'], {
  cwd: backendDir,
  stdio: 'inherit',
  // uv can be a .cmd shim on Windows, which needs a shell to run
  shell: process.platform === 'win32'
})
if (res.error) {
  console.error(
    `build:backend: could not run uv (${res.error.message}). Is uv installed and on PATH?`
  )
  process.exit(1)
}
process.exit(res.status ?? 1)
