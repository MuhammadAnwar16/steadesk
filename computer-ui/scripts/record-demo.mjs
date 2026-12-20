// npm run demo:record — records the README demo GIF (macOS).
//
// Launches the built app against ../computer-agent/demo/server.py: the real
// backend, tools and approval flow on a throwaway home folder, with only the
// model's replies scripted. No API key or cost, and it never touches the real
// mouse, keyboard or screen (frames are captured from the app's own page).
// Writes ../computer-agent/docs/demo.gif, plus approval.png and result.png.
// Run `npm run build` first.
import { _electron as electron } from 'playwright-core'
import { createRequire } from 'node:module'
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  realpathSync,
  rmSync,
  writeFileSync
} from 'node:fs'
import { spawnSync } from 'node:child_process'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const BACKEND = resolve(ROOT, '..', 'computer-agent')
const PYTHON = join(BACKEND, '.venv', 'bin', 'python')
const DOCS = join(BACKEND, 'docs')
const PROMPT = 'Total the invoices in Downloads and move the old drafts to an Archive folder'

if (process.platform !== 'darwin') throw new Error('demo:record runs on macOS only')
if (!existsSync(join(ROOT, 'out', 'main', 'index.js'))) throw new Error('run `npm run build` first')
if (!existsSync(PYTHON)) throw new Error('run `uv sync` in ../computer-agent first')

const tmp = realpathSync.native(mkdtempSync(join(tmpdir(), 'steadesk-demo-')))
const home = join(tmp, 'home')
const framesDir = join(tmp, 'frames')
for (const dir of [home, framesDir, DOCS]) mkdirSync(dir, { recursive: true })

const env = {
  ...process.env,
  STEADESK_HOME: join(tmp, 'app-home'),
  STEADESK_DEMO_HOME: home,
  STEADESK_USER_NAME: 'Sam',
  STEADESK_BACKEND_CMD: `"${PYTHON}" -m demo.server`,
  STEADESK_BACKEND_DIR: BACKEND
}
for (const key of [
  'STEADESK_BACKEND_URL',
  'STEADESK_TOKEN',
  'ELECTRON_RUN_AS_NODE',
  'ELECTRON_RENDERER_URL'
])
  delete env[key]

const wait = (ms) => new Promise((r) => setTimeout(r, ms))
const app = await electron.launch({
  executablePath: createRequire(import.meta.url)('electron'),
  args: [ROOT, `--user-data-dir=${join(tmp, 'profile')}`],
  env,
  timeout: 60_000
})

try {
  const page = await app.firstWindow()
  page.setDefaultTimeout(60_000)
  await app.evaluate(({ BrowserWindow }) =>
    BrowserWindow.getAllWindows()[0].setContentSize(1120, 700)
  )
  // A stray real click would answer the approval card; scripted input still works.
  await app.evaluate(({ BrowserWindow }) => {
    const win = BrowserWindow.getAllWindows()[0]
    win.setIgnoreMouseEvents(true)
    win.setFocusable(false)
  })
  // Live view would show the real screen; keep it closed.
  await page.evaluate(() => {
    localStorage.setItem('steadesk-live-view-open', 'false')
    localStorage.setItem('steadesk-theme', 'light')
    localStorage.setItem('steadesk-notifications', 'false')
  })
  await page.reload()
  const composer = page.getByPlaceholder('Assign a task or ask anything')
  await composer.waitFor()
  await wait(2500)
  const skip = page.getByText('Continue anyway')
  if (await skip.isVisible()) await skip.click()
  await wait(500)

  const frames = []
  let recording = true
  const recorder = (async () => {
    let last = Date.now()
    while (recording) {
      const file = `${String(frames.length + 1).padStart(4, '0')}.png`
      await page.screenshot({ path: join(framesDir, file), scale: 'device' })
      const now = Date.now()
      frames.push({ file, ms: now - last })
      last = now
      await wait(60)
    }
  })()

  try {
    await wait(1200)
    await composer.click()
    await composer.pressSequentially(PROMPT, { delay: 38 })
    await wait(500)
    await composer.press('Enter')

    const card = page.getByRole('group', { name: 'Steadesk wants to run a command' })
    await card.waitFor()
    await wait(2600)
    await page.screenshot({ path: join(DOCS, 'approval.png'), scale: 'device' })
    const approve = card.getByRole('button', { name: 'Approve', exact: true })
    await approve.hover()
    await wait(500)
    await approve.click()

    await page.locator('.turn-footer').waitFor()
    await wait(4000)
    await page.screenshot({ path: join(DOCS, 'result.png'), scale: 'device' })
  } finally {
    recording = false
    await recorder
  }

  const archived = readdirSync(join(home, 'Downloads', 'Archive'))
  if (archived.length !== 2) throw new Error(`drafts were not moved: ${archived}`)

  writeFileSync(join(framesDir, 'frames.json'), JSON.stringify(frames))
  const gif = spawnSync(PYTHON, ['-m', 'demo.make_gif', framesDir, join(DOCS, 'demo.gif')], {
    cwd: BACKEND,
    stdio: 'inherit'
  })
  if (gif.status !== 0) throw new Error('GIF conversion failed')
} finally {
  await app.close()
  rmSync(tmp, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 })
}
