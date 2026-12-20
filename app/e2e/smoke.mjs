// Electron smoke test: launches the built app (out/) against e2e/mock-backend.mjs
// and walks the main flow. Run `npm run build` first, then `npm run test:e2e`.
//
//   backend ready → add an API key → send a task → approval card → Approve → result + cost
//   summary → Replay opens → Esc closes it → step details → dark theme
//
// The app spawns the mock itself (STEADESK_BACKEND_CMD), as it would the real
// backend. STEADESK_HOME and the Chromium profile live in a temp dir, so your
// own settings and chats are not touched. On failure a screenshot is saved to
// test-results/e2e-failure.png.
import { _electron as electron } from 'playwright-core'
import { createRequire } from 'node:module'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const MOCK = join(ROOT, 'e2e', 'mock-backend.mjs')
const RESULTS = join(ROOT, 'test-results')
const TIMEOUT = 30_000

if (!existsSync(join(ROOT, 'out', 'main', 'index.js'))) {
  console.error('out/ is missing: run `npm run build` before `npm run test:e2e`.')
  process.exit(1)
}

// Native realpath: /var → /private/var on macOS, 8.3 short names → long on Windows.
const tmp = realpathSync.native(mkdtempSync(join(tmpdir(), 'steadesk-e2e-')))
const env = {
  ...process.env,
  STEADESK_HOME: join(tmp, 'home'),
  STEADESK_BACKEND_CMD: `"${process.execPath}" "${MOCK}"`,
  STEADESK_BACKEND_DIR: join(ROOT, 'e2e'),
  MOCK_KEY: ''
}
for (const key of [
  'STEADESK_BACKEND_URL',
  'STEADESK_TOKEN',
  'ELECTRON_RUN_AS_NODE',
  'ELECTRON_RENDERER_URL'
]) {
  delete env[key]
}
mkdirSync(env.STEADESK_HOME)

const started = Date.now()
const log = (msg) => console.log(`[e2e +${((Date.now() - started) / 1000).toFixed(1)}s] ${msg}`)

// `require('electron')` from Node gives the path to the Electron binary.
const electronPath = createRequire(import.meta.url)('electron')
const app = await electron.launch({
  executablePath: electronPath,
  args: [ROOT, `--user-data-dir=${join(tmp, 'profile')}`],
  env,
  timeout: 60_000
})
const electronPid = app.process().pid
let page = null
let failed = false

try {
  // Settings (localStorage) must come from the temp profile, never the real one.
  const userData = await app.evaluate(({ app }) => app.getPath('userData'))
  const inTmp = (p) => (process.platform === 'win32' ? p.toLowerCase() : p)
  if (!inTmp(userData).startsWith(inTmp(tmp))) {
    throw new Error(`not using the temp profile: ${userData}`)
  }

  page = await app.firstWindow()
  page.setDefaultTimeout(TIMEOUT)
  page.on('pageerror', (e) => console.log('[pageerror]', e.message))

  await page.evaluate(() => localStorage.setItem('steadesk-notifications', 'false'))
  await page.reload()

  // 1. Backend ready, no API key yet: a refused key says why, a good one brings the composer.
  const composer = page.getByPlaceholder('Assign a task or ask anything')
  const keyField = page.getByLabel('Anthropic (Claude) API key')
  await keyField.waitFor({ timeout: 60_000 })
  if (await composer.isVisible()) throw new Error('the composer shows without an API key')
  await keyField.fill('sk-ant-wrong')
  await keyField.press('Enter')
  await page.getByText("didn't accept this key").waitFor()
  await keyField.fill('sk-ant-mock-key-1234')
  await page.getByRole('button', { name: 'Save key' }).click()
  await composer.waitFor()
  log('API key added')
  const info = await page.evaluate(() => window.windowAPI.getBackendInfo())
  if (info.status !== 'ready' || info.mode !== 'managed') {
    throw new Error(`backend not ready/managed: ${JSON.stringify({ ...info, token: '…' })}`)
  }
  log(`backend ready at ${info.baseUrl}`)

  // 2. Attach a file, ask for a plan first, and send a task.
  await page.locator('input[type=file]').setInputFiles(MOCK)
  await page.getByRole('button', { name: 'Remove mock-backend.mjs' }).waitFor()
  await page.getByTitle('Before making changes').click()
  await page.getByRole('menuitemradio', { name: 'Plan first' }).click()
  await composer.fill('Tidy up my desktop')
  await composer.press('Enter')
  await page.getByText('Tidy up my desktop').first().waitFor()
  await page.locator('.ask-files').getByText('mock-backend.mjs').waitFor()
  log('task sent with a file')

  // Change the plan, then start.
  await page.getByRole('textbox', { name: 'Plan' }).fill('1. Only old-report.txt')
  await page.getByRole('button', { name: 'Start', exact: true }).click()
  await page.getByText('The plan you approved').click()
  await page.getByText('Only old-report.txt').waitFor()
  log('plan changed and approved')

  // 3. Approval card → Approve.
  const card = page.getByRole('group', { name: 'Steadesk wants to run a command' })
  await card.waitFor()
  if (!(await page.getByText('Only old-report.txt').isVisible()))
    throw new Error('the opened plan closed when the next step arrived')

  // Leave the chat while it waits: the sidebar and home screen say so, and
  // coming back shows the same request.
  await page.getByRole('button', { name: 'New task' }).click()
  await page.getByText('Needs your approval:').waitFor()
  if (await card.isVisible()) throw new Error('the approval card is still on the home screen')
  await page.getByRole('button', { name: 'Needs you: Tidy up my desktop' }).click()
  await card.waitFor()
  log('left the chat and came back')

  // Pause and resume.
  await page.getByRole('button', { name: 'Pause task' }).click()
  await page.getByText('Steadesk waits before its next action.').waitFor()
  await page.getByRole('button', { name: 'Resume', exact: true }).click()
  await page.getByText('Steadesk waits before its next action.').waitFor({ state: 'detached' })
  log('paused and resumed')

  // Write to the running task.
  const running = page.getByPlaceholder('Add something or correct it while Steadesk works')
  await running.fill('Keep the photos')
  await running.press('Enter')
  await page.locator('.ask-text').getByText('Keep the photos').waitFor()
  log('message sent to the running task')

  await card.getByRole('button', { name: 'Approve', exact: true }).click()
  await card.waitFor({ state: 'detached' })
  await page.getByText('Approved:').waitFor()
  log('approved')

  // 4. Result + cost summary (2 calls × 4,300 tokens, 2 × $0.0123).
  await page.getByText('report is ready').waitFor()
  const footer = page.locator('.turn-footer').last()
  const summary = (await footer.locator('.turn-footer-usage').textContent())?.trim()
  if (summary !== '8.6K tokens · $0.025') throw new Error(`unexpected cost summary: "${summary}"`)
  log(`result shown, cost summary "${summary}"`)

  // The files it changed can be put back.
  await page.getByRole('button', { name: 'Undo all' }).click()
  await page.getByText('Undone').nth(1).waitFor()
  log('file changes undone')

  // 5. Replay opens on step 1 of 2 and closes on Esc.
  await footer.getByRole('button', { name: 'Replay' }).click()
  const dialog = page.getByRole('dialog', { name: 'Task replay' })
  await dialog.waitFor()
  await dialog.getByText('Step 1 of 2').waitFor()
  await page.keyboard.press('Escape')
  await dialog.waitFor({ state: 'detached' })
  log('replay opened and closed')

  // 6. A step opens to show the exact command and its result.
  await page.getByRole('button', { name: 'Ran ls ~/Desktop' }).click()
  await page.locator('pre.output', { hasText: /^old-report.txt$/ }).waitFor()
  log('step details shown')

  // Search looks inside chats, the activity page lists changes, a question can be saved.
  await page.getByLabel('Search chats').fill('quarterly')
  await page.getByText('…the quarterly report is ready').waitFor()
  await page.getByLabel('Clear search').click()
  await page.getByRole('button', { name: 'Save as a task to run again' }).click()
  await page.getByRole('switch', { name: 'Run on a schedule' }).click()
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await page.getByRole('button', { name: 'Saved tasks' }).click()
  await page.getByText('Every day at 09:00').waitFor()
  await page.getByRole('button', { name: 'Activity' }).click()
  await page.getByText('You approved').waitFor()
  if (await page.getByText('ls ~/Desktop').isVisible())
    throw new Error('reading is listed as a change')
  await page.getByRole('button', { name: /Ran rm/ }).click()
  log('search, saved task and activity')

  // 7. Settings: switching to dark applies at once.
  await page.getByRole('button', { name: 'Settings' }).click()
  await page.getByText('Key ending in 1234').waitFor()
  await page.getByLabel('Add to apps').fill('Photos')
  await page.getByLabel('Add to apps').press('Enter')
  await page.getByRole('button', { name: 'Allow Photos again' }).waitFor()
  await page.getByRole('radio', { name: 'Dark' }).click()
  await page.locator(':root[data-theme="dark"]').waitFor()
  await page.keyboard.press('Escape')
  await page.getByRole('dialog', { name: 'Settings' }).waitFor({ state: 'detached' })
  log('app blocked, theme switched')

  // 8. Removing the key asks first, then the setup card is back.
  await page.getByRole('button', { name: 'Settings' }).click()
  await page.getByRole('button', { name: 'Remove Anthropic (Claude) key' }).click()
  await page.getByRole('button', { name: 'Remove', exact: true }).click()
  await page.getByText('No key yet').nth(1).waitFor()
  await page.keyboard.press('Escape')
  await keyField.waitFor()
  log('API key removed')
} catch (err) {
  failed = true
  console.error('[e2e] FAILED:', err)
  if (page) {
    mkdirSync(RESULTS, { recursive: true })
    const shot = join(RESULTS, 'e2e-failure.png')
    await page.screenshot({ path: shot }).catch(() => {})
    console.error(`[e2e] screenshot: ${shot}`)
  }
} finally {
  await shutdown()
}

async function shutdown() {
  // Normal quit: the app stops the backend it spawned (before-quit handler).
  let timer
  await Promise.race([
    app.close().catch(() => {}),
    new Promise((r) => (timer = setTimeout(r, 15_000)))
  ])
  clearTimeout(timer)
  // Safety net: nothing may outlive the test.
  for (const pid of [electronPid, mockPid()]) {
    if (pid && isAlive(pid)) {
      console.error(`[e2e] killing leftover process ${pid}`)
      try {
        process.kill(pid, 'SIGKILL')
      } catch {
        // already gone
      }
    }
  }
  rmSync(tmp, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 })
  log(failed ? 'FAIL' : 'PASS')
  process.exitCode = failed ? 1 : 0
}

function mockPid() {
  try {
    return Number(readFileSync(join(env.STEADESK_HOME, 'mock.pid'), 'utf8')) || null
  } catch {
    return null
  }
}

function isAlive(pid) {
  try {
    process.kill(pid, 0)
    return true
  } catch {
    return false
  }
}
