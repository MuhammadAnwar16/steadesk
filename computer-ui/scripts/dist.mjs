// npm run dist:mac | dist:win — build the backend, build the app, then package
// it for that OS. macOS packages only the host arch, because the PyInstaller
// backend in ../computer-agent/dist is built for the host arch.
import { spawnSync } from 'node:child_process'

const os = process.argv[2]
if (os !== 'mac' && os !== 'win') {
  console.error('usage: node scripts/dist.mjs <mac|win>')
  process.exit(1)
}

/** @param {string} cmd @param {string[]} args @returns {void} */
function run(cmd, args) {
  console.log(`\n> ${cmd} ${args.join(' ')}`)
  const res = spawnSync(cmd, args, { stdio: 'inherit', shell: process.platform === 'win32' })
  if (res.status !== 0) process.exit(res.status ?? 1)
}

run('npm', ['run', 'build:backend'])
run('npm', ['run', 'build'])
const arch = os === 'mac' ? [`--${process.arch === 'arm64' ? 'arm64' : 'x64'}`] : ['--x64']
// Where installed apps look for updates, e.g. https://example.com/steadesk (a folder with
// the files electron-builder writes to dist/). Without it the build doesn't update itself.
// macOS only installs updates for a signed app.
const feed = process.env.STEADESK_UPDATE_URL
const publish = feed ? ['-c.publish.provider=generic', `-c.publish.url=${feed}`] : []
run('npx', ['electron-builder', `--${os}`, ...arch, ...publish, '--publish', 'never'])
