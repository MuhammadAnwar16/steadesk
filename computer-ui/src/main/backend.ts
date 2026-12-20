/**
 * Backend process manager — launches the Python backend (or connects to an
 * external one), tracks its health and kills it (with its process tree) on quit.
 *
 * Resolution order:
 *   1. STEADESK_BACKEND_URL set  → external mode (no spawn, token from STEADESK_TOKEN / token file)
 *   2. app.isPackaged          → spawn <resources>/backend/steadesk-backend[.exe]
 *   3. dev                     → spawn STEADESK_BACKEND_CMD (default `uv run python server.py`)
 *                                in STEADESK_BACKEND_DIR (default ../computer-agent)
 *   Spawn failure (ENOENT…)    → external mode at http://127.0.0.1:8000 + token file
 */
import { app, BrowserWindow } from 'electron'
import { spawn, spawnSync, type ChildProcess } from 'child_process'
import { createServer } from 'net'
import { randomBytes } from 'crypto'
import { createWriteStream, existsSync, readFileSync, statSync, type WriteStream } from 'fs'
import { delimiter, join, resolve } from 'path'
import { homedir } from 'os'

export type BackendStatus = 'starting' | 'ready' | 'failed'

export interface BackendInfo {
  baseUrl: string
  wsUrl: string
  token: string | null
  status: BackendStatus
  /** 'managed' = spawned by Electron, 'external' = started by someone else */
  mode: 'managed' | 'external'
  error?: string
  logPath?: string
}

const IS_WIN = process.platform === 'win32'
const DEFAULT_EXTERNAL_URL = 'http://127.0.0.1:8000'
const HEALTH_INTERVAL_MS = 300
const HEALTH_TIMEOUT_MS = 90_000
const KILL_GRACE_MS = 3_000
const TAIL_LINES = 20

// ── Module state ─────────────────────────────────────────────────────────────

let child: ChildProcess | null = null
let logStream: WriteStream | null = null
let logPath: string | undefined
let outputTail: string[] = []
let generation = 0 // bumps on every (re)start; stale callbacks check it
let info: BackendInfo = {
  baseUrl: DEFAULT_EXTERNAL_URL,
  wsUrl: toWsUrl(DEFAULT_EXTERNAL_URL),
  token: null,
  status: 'starting',
  mode: 'external'
}

// ── Helpers ──────────────────────────────────────────────────────────────────

function toWsUrl(baseUrl: string): string {
  return baseUrl.replace(/^http/i, 'ws')
}

/** Token for external mode: STEADESK_TOKEN env, else $STEADESK_HOME|~/.steadesk/api_token. Re-read every call. */
function readExternalToken(): string | null {
  const fromEnv = process.env['STEADESK_TOKEN']?.trim()
  if (fromEnv) return fromEnv
  const home = process.env['STEADESK_HOME'] || join(homedir(), '.steadesk')
  try {
    return readFileSync(join(home, 'api_token'), 'utf8').trim() || null
  } catch {
    return null
  }
}

function log(line: string): void {
  const stamped = `[steadesk ${new Date().toISOString()}] ${line}\n`
  console.log(stamped.trimEnd())
  logStream?.write(stamped)
}

function setInfo(patch: Partial<BackendInfo>): void {
  info = { ...info, ...patch }
  if (patch.status !== 'failed' && !('error' in patch)) delete info.error
  for (const win of BrowserWindow.getAllWindows()) {
    if (!win.isDestroyed()) win.webContents.send('backend:status', getBackendInfo())
  }
}

/** Snapshot for the renderer. External mode re-reads the token (a backend restart rotates it). */
export function getBackendInfo(): BackendInfo {
  if (info.mode === 'external') return { ...info, token: readExternalToken() }
  return { ...info }
}

function freePort(): Promise<number> {
  return new Promise((res, rej) => {
    const srv = createServer()
    srv.unref()
    srv.on('error', rej)
    srv.listen(0, '127.0.0.1', () => {
      const addr = srv.address()
      const port = typeof addr === 'object' && addr ? addr.port : 0
      srv.close(() => (port ? res(port) : rej(new Error('Could not pick a free port'))))
    })
  })
}

/** Split a command line into argv, honouring "double" and 'single' quotes. No shell expansion. */
export function splitCommand(cmd: string): string[] {
  const out: string[] = []
  let cur = ''
  let quote: '"' | "'" | null = null
  let has = false
  for (const ch of cmd.trim()) {
    if (quote) {
      if (ch === quote) quote = null
      else cur += ch
    } else if (ch === '"' || ch === "'") {
      quote = ch
      has = true
    } else if (/\s/.test(ch)) {
      if (has || cur) out.push(cur)
      cur = ''
      has = false
    } else {
      cur += ch
    }
  }
  if (has || cur) out.push(cur)
  return out
}

/**
 * On Windows, find what `cmd` resolves to on PATH/PATHEXT. `.cmd`/`.bat` shims
 * (npm, some uv installs) can't be spawned without a shell, so the caller
 * switches to `shell: true` only for those.
 */
function windowsNeedsShell(cmd: string, cwd: string): boolean {
  if (!IS_WIN) return false
  if (/\.(cmd|bat)$/i.test(cmd)) return true
  if (/\.(exe|com)$/i.test(cmd)) return false
  const exts = (process.env['PATHEXT'] || '.COM;.EXE;.BAT;.CMD').split(';').filter(Boolean)
  const hasDir = /[\\/]/.test(cmd)
  const dirs = hasDir ? [cwd] : [cwd, ...(process.env['PATH'] || '').split(delimiter)]
  for (const dir of dirs) {
    for (const ext of exts) {
      const candidate = resolve(dir, cmd + ext)
      try {
        if (statSync(candidate).isFile()) return /\.(cmd|bat)$/i.test(ext)
      } catch {
        // keep looking
      }
    }
  }
  return false
}

function quoteForCmd(arg: string): string {
  return /[\s"&|<>^]/.test(arg) ? `"${arg.replace(/"/g, '""')}"` : arg
}

interface LaunchPlan {
  command: string
  args: string[]
  cwd: string
  label: string
}

function resolveLaunchPlan(): LaunchPlan {
  if (app.isPackaged) {
    const dir = join(process.resourcesPath, 'backend')
    const exe = join(dir, IS_WIN ? 'steadesk-backend.exe' : 'steadesk-backend')
    return { command: exe, args: [], cwd: dir, label: exe }
  }
  const raw = process.env['STEADESK_BACKEND_CMD']?.trim() || 'uv run python server.py'
  const [command, ...args] = splitCommand(raw)
  const cwd = process.env['STEADESK_BACKEND_DIR']?.trim()
    ? resolve(process.env['STEADESK_BACKEND_DIR']!.trim())
    : resolve(app.getAppPath(), '..', 'computer-agent')
  return { command, args, cwd, label: raw }
}

function openLog(): void {
  try {
    logStream?.end()
  } catch {
    // ignore
  }
  logPath = join(app.getPath('logs'), 'backend.log')
  try {
    logStream = createWriteStream(logPath, { flags: 'w' }) // truncated each launch
    logStream.on('error', () => {
      logStream = null
    })
  } catch {
    logStream = null
  }
}

function captureOutput(chunk: Buffer): void {
  logStream?.write(chunk)
  const lines = chunk
    .toString('utf8')
    .split(/\r?\n/)
    .filter((l) => l.trim())
  outputTail.push(...lines)
  if (outputTail.length > TAIL_LINES) outputTail = outputTail.slice(-TAIL_LINES)
}

// ── Health polling ───────────────────────────────────────────────────────────

async function pollHealth(gen: number): Promise<void> {
  const deadline = Date.now() + HEALTH_TIMEOUT_MS
  let lastProblem = 'no response'
  while (gen === generation && info.status === 'starting') {
    const token = info.mode === 'external' ? readExternalToken() : info.token
    try {
      const res = await fetch(`${info.baseUrl}/api/health`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        signal: AbortSignal.timeout(2000)
      })
      if (gen !== generation) return
      // External backends predating /api/health answer 404 — they're up, so accept that too.
      if (res.ok || (info.mode === 'external' && res.status === 404)) {
        log(`backend ready at ${info.baseUrl} (health ${res.status})`)
        setInfo({ status: 'ready' })
        return
      }
      lastProblem =
        res.status === 401
          ? 'the backend rejected the API token'
          : `health check returned ${res.status}`
    } catch (err) {
      const e = err as Error & { cause?: { code?: string } }
      lastProblem =
        e?.cause?.code === 'ECONNREFUSED'
          ? 'connection refused'
          : e?.cause?.code || e?.message || 'no response'
    }
    if (Date.now() > deadline) {
      if (gen !== generation) return
      const secs = Math.round(HEALTH_TIMEOUT_MS / 1000)
      const msg =
        info.mode === 'external'
          ? `Couldn't reach the Steadesk backend at ${info.baseUrl} within ${secs}s (${lastProblem}).`
          : `The Steadesk backend didn't become ready within ${secs}s (${lastProblem}).`
      log(msg)
      setInfo({ status: 'failed', error: msg, logPath })
      return
    }
    await new Promise((r) => setTimeout(r, HEALTH_INTERVAL_MS))
  }
}

// ── Start / stop ─────────────────────────────────────────────────────────────

function startExternal(baseUrl: string, reason: string, gen: number): void {
  const clean = baseUrl.replace(/\/+$/, '')
  log(`external mode: ${reason} → ${clean}`)
  info = {
    baseUrl: clean,
    wsUrl: toWsUrl(clean),
    token: null,
    status: 'starting',
    mode: 'external'
  }
  setInfo({ logPath })
  void pollHealth(gen)
}

/** Start (or restart) the backend. Resolves once the launch is underway, not when ready. */
export async function startBackend(): Promise<void> {
  await stopBackend()
  const gen = ++generation
  openLog()
  outputTail = []

  const external = process.env['STEADESK_BACKEND_URL']?.trim()
  if (external) {
    startExternal(external, 'STEADESK_BACKEND_URL is set', gen)
    return
  }

  const plan = resolveLaunchPlan()
  if (!plan.command) {
    startExternal(DEFAULT_EXTERNAL_URL, 'STEADESK_BACKEND_CMD is empty', gen)
    return
  }
  if (!existsSync(plan.cwd)) {
    startExternal(DEFAULT_EXTERNAL_URL, `backend directory not found: ${plan.cwd}`, gen)
    return
  }

  let port: number
  try {
    port = await freePort()
  } catch (err) {
    startExternal(DEFAULT_EXTERNAL_URL, `could not pick a port: ${(err as Error).message}`, gen)
    return
  }
  const token = randomBytes(32).toString('base64url')
  const baseUrl = `http://127.0.0.1:${port}`
  info = { baseUrl, wsUrl: toWsUrl(baseUrl), token, status: 'starting', mode: 'managed', logPath }
  setInfo({})

  const useShell = windowsNeedsShell(plan.command, plan.cwd)
  log(`spawning "${plan.label}" in ${plan.cwd} on port ${port}${useShell ? ' (via shell)' : ''}`)

  let proc: ChildProcess
  try {
    proc = spawn(
      useShell ? quoteForCmd(plan.command) : plan.command,
      useShell ? plan.args.map(quoteForCmd) : plan.args,
      {
        cwd: plan.cwd,
        env: {
          ...process.env,
          STEADESK_PORT: String(port),
          STEADESK_TOKEN: token,
          // The agent refuses to click or type in windows of this process
          STEADESK_APP_PID: String(process.pid),
          PYTHONUNBUFFERED: '1'
        },
        stdio: ['ignore', 'pipe', 'pipe'],
        detached: !IS_WIN, // own process group → kill(-pid) takes the whole tree
        windowsHide: true,
        shell: useShell
      }
    )
  } catch (err) {
    startExternal(DEFAULT_EXTERNAL_URL, `spawn failed: ${(err as Error).message}`, gen)
    return
  }
  child = proc
  proc.stdout?.on('data', captureOutput)
  proc.stderr?.on('data', captureOutput)

  let spawned = false
  proc.once('spawn', () => {
    spawned = true
    void pollHealth(gen)
  })
  proc.once('error', (err: NodeJS.ErrnoException) => {
    if (gen !== generation) return
    if (!spawned) {
      child = null
      startExternal(
        DEFAULT_EXTERNAL_URL,
        `could not start "${plan.label}" (${err.code || err.message})`,
        gen
      )
    } else {
      log(`backend process error: ${err.message}`)
    }
  })
  proc.once('exit', (code, signal) => {
    if (child === proc) child = null
    if (gen !== generation || !spawned) return
    const how = signal ? `signal ${signal}` : `exit code ${code}`
    log(`backend exited (${how})`)
    const tail = outputTail.slice(-8).join('\n')
    const lead =
      info.status === 'ready'
        ? `The Steadesk backend stopped unexpectedly (${how}).`
        : `The Steadesk backend exited before it was ready (${how}).`
    setInfo({ status: 'failed', error: tail ? `${lead}\n${tail}` : lead, logPath })
  })
}

function killTree(pid: number, signal: NodeJS.Signals): void {
  try {
    if (IS_WIN) {
      spawnSync('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true })
    } else {
      process.kill(-pid, signal)
    }
  } catch {
    // already gone
  }
}

/** Stop the managed child (SIGTERM, SIGKILL after 3s). No-op in external mode. */
export function stopBackend(): Promise<void> {
  const proc = child
  child = null
  generation++ // ignore callbacks from the old process
  if (!proc || proc.pid === undefined || proc.exitCode !== null || proc.signalCode !== null) {
    return Promise.resolve()
  }
  const pid = proc.pid
  log(`stopping backend (pid ${pid})`)
  return new Promise((res) => {
    const timer = setTimeout(() => {
      killTree(pid, 'SIGKILL')
      res()
    }, KILL_GRACE_MS)
    proc.once('exit', () => {
      clearTimeout(timer)
      // Grandchildren (e.g. python under `uv run`) may outlive the leader — sweep the group.
      if (!IS_WIN) killTree(pid, 'SIGKILL')
      res()
    })
    killTree(pid, 'SIGTERM')
  })
}

/** Synchronous last-resort kill for process 'exit' / crashes. */
export function killBackendSync(): void {
  const proc = child
  if (!proc || proc.pid === undefined) return
  child = null
  killTree(proc.pid, 'SIGKILL')
}

export function isBackendRunning(): boolean {
  return !!child && child.exitCode === null && child.signalCode === null
}
