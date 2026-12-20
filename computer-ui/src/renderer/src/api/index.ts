import type {
  AgentStep,
  TaskStatus,
  SessionMeta,
  ApprovalRequest,
  ApprovalDecision,
  ApprovalOutcome,
  AgentAction,
  Attachment,
  TaskUsage
} from '../types'

export const AUTH_ERROR_MESSAGE =
  "Can't authenticate with the Steadesk backend — try restarting Steadesk (or, if you run the backend yourself, check ~/.steadesk/api_token)."

/** Thrown when no token is available or the backend still rejects it after a refresh. */
export class AuthError extends Error {
  constructor() {
    super(AUTH_ERROR_MESSAGE)
    this.name = 'AuthError'
  }
}

// ── Backend location + token ────────────────────────────────
// The main process launches the backend on a free port with a fresh token
// (or points at an external one). Cached here; refreshed on 401 and whenever
// main pushes a status change.

export type BackendInfo = Awaited<ReturnType<Window['windowAPI']['getBackendInfo']>>
export type BackendStatus = BackendInfo['status']

const FALLBACK: BackendInfo = {
  baseUrl: 'http://127.0.0.1:8000',
  wsUrl: 'ws://127.0.0.1:8000',
  token: null,
  status: 'starting',
  mode: 'external'
}

let cachedInfo: BackendInfo | null = null
let infoPromise: Promise<BackendInfo> | null = null
const statusListeners = new Set<(info: BackendInfo) => void>()
const readyWaiters = new Set<() => void>()

function applyInfo(next: BackendInfo): BackendInfo {
  cachedInfo = next
  if (next.status !== 'starting') {
    for (const wake of readyWaiters) wake()
    readyWaiters.clear()
  }
  for (const l of statusListeners) l(next)
  return next
}

// Live status pushes from main
window.windowAPI?.onBackendStatus?.((info) => applyInfo(info))

/** Current backend info (cached; `refresh` re-asks main, which re-reads the token file in external mode). */
export async function getBackendInfo(refresh = false): Promise<BackendInfo> {
  if (!refresh && cachedInfo) return cachedInfo
  if (refresh || !infoPromise) {
    infoPromise = window.windowAPI
      .getBackendInfo()
      .catch(() => cachedInfo ?? FALLBACK)
      .then(applyInfo)
  }
  return infoPromise
}

/** Subscribe to backend status changes. Returns an unsubscribe function. */
export function onBackendStatus(cb: (info: BackendInfo) => void): () => void {
  statusListeners.add(cb)
  return () => {
    statusListeners.delete(cb)
  }
}

/** Ask main to stop + relaunch the backend (the "Retry" button). */
export async function restartBackend(): Promise<BackendInfo> {
  return applyInfo(await window.windowAPI.restartBackend())
}

/** Resolves once the backend has left the 'starting' state (ready or failed). */
async function whenSettled(): Promise<BackendInfo> {
  const info = await getBackendInfo()
  if (info.status !== 'starting') return info
  await new Promise<void>((res) => readyWaiters.add(res))
  return cachedInfo ?? info
}

/**
 * fetch() against the backend with `Authorization: Bearer <token>`.
 * Waits while the backend is still starting. On a 401 the backend info is
 * re-read once and the request retried once; if it is still unauthorised
 * (or no token exists) an AuthError is thrown.
 */
async function authFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const send = (info: BackendInfo, token: string): Promise<Response> => {
    const headers = new Headers(init.headers)
    headers.set('Authorization', `Bearer ${token}`)
    return fetch(`${info.baseUrl}${path}`, { ...init, headers })
  }

  let info = await whenSettled()
  if (!info.token) info = await getBackendInfo(true)
  if (!info.token) throw new AuthError()

  let res = await send(info, info.token)
  if (res.status !== 401) return res

  const fresh = await getBackendInfo(true)
  if (!fresh.token) throw new AuthError()
  res = await send(fresh, fresh.token)
  if (res.status === 401) throw new AuthError()
  return res
}

export interface RunTaskPayload {
  query: string
  model?: string
  session_id?: string
  /** Auto-approve "write" tier actions (dangerous ones stay blocked). */
  trust_mode?: boolean
  /** Stop the task once its spend reaches this many dollars (omit for no limit). */
  budget_usd?: number
  /** Show a plan to edit or turn down before anything happens */
  plan_first?: boolean
  attachments?: string[]
}

/**
 * Request body for `startTask`. `budget_usd` is only sent when a budget is set
 * (null / 0 = no limit); `trust_mode` defaults to false ("Ask first").
 */
export function buildTaskPayload(
  query: string,
  opts: {
    model?: string
    sessionId?: string | null
    trustMode?: boolean
    budgetUsd?: number | null
    planFirst?: boolean
    attachments?: Attachment[]
  } = {}
): RunTaskPayload {
  return {
    query,
    model: opts.model,
    session_id: opts.sessionId ?? undefined,
    trust_mode: opts.trustMode ?? false,
    ...(opts.budgetUsd ? { budget_usd: opts.budgetUsd } : {}),
    ...(opts.planFirst ? { plan_first: true } : {}),
    ...(opts.attachments?.length ? { attachments: opts.attachments.map((a) => a.path) } : {})
  }
}

export interface TaskUpdate {
  task_id: string
  type?:
    | 'delta'
    | 'step'
    | 'usage'
    | 'done'
    | 'error'
    | 'approval_request'
    | 'approval_resolved'
    | 'paused'
    | 'message'
  status: TaskStatus
  delta?: string
  paused?: boolean | null
  /** What you wrote while it ran, confirmed by the backend */
  message?: string | null
  /** Why it paused, when Steadesk did it itself */
  reason?: string | null
  step?: AgentStep
  result?: string
  error?: string
  /** `usage` frames (after every model call) and the final `done` frame (may be null there) */
  usage?: TaskUsage | null
  /** approval_request carries the full request; approval_resolved carries id + decision */
  approval?: Partial<ApprovalRequest> & { id: string; decision?: ApprovalOutcome; text?: string }
}

export async function startTask(
  payload: RunTaskPayload
): Promise<{ task_id: string; session_id: string }> {
  const res = await authFetch('/api/tasks', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  })
  if (!res.ok) throw new Error(`Failed to start task: ${res.statusText || res.status}`)
  return res.json()
}

export async function stopTask(taskId: string): Promise<void> {
  const res = await authFetch(`/api/tasks/${taskId}`, { method: 'DELETE' })
  if (!res.ok && res.status !== 404) throw new Error(`Couldn't stop the task (${res.status})`)
}

export async function pauseTask(taskId: string, pause: boolean): Promise<void> {
  const res = await authFetch(`/api/tasks/${taskId}/${pause ? 'pause' : 'resume'}`, {
    method: 'POST'
  })
  // 409: it finished in the meantime
  if (!res.ok && res.status !== 409) throw new Error(`Couldn't pause the task (${res.status})`)
}

/** Tell the running task something. False when it had already finished. */
export async function sendMessage(taskId: string, text: string): Promise<boolean> {
  const res = await authFetch(`/api/tasks/${taskId}/messages`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text })
  })
  if (res.status === 409) return false
  if (!res.ok) throw await failure(res, "Couldn't send your message.")
  return true
}

/** Keep a pasted picture, so a task can use it like any other file. */
export async function uploadPicture(file: File): Promise<Attachment> {
  const res = await authFetch(`/api/attachments?name=${encodeURIComponent(file.name)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream' },
    body: file
  })
  if (!res.ok) throw await failure(res, "Couldn't add that picture.")
  return res.json()
}

/**
 * Answer a pending approval request.
 * Returns 'ok' (204), 'already-resolved' (409) or 'unknown' (404); throws otherwise.
 */
export async function respondToApproval(
  taskId: string,
  approvalId: string,
  decision: ApprovalDecision,
  text?: string
): Promise<'ok' | 'already-resolved' | 'unknown'> {
  const res = await authFetch(
    `/api/tasks/${encodeURIComponent(taskId)}/approvals/${encodeURIComponent(approvalId)}`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ decision, ...(text ? { text } : {}) })
    }
  )
  if (res.status === 409) return 'already-resolved'
  if (res.status === 404) return 'unknown'
  if (!res.ok) throw new Error(`Couldn't send your answer (${res.status})`)
  return 'ok'
}

/**
 * Stream TaskUpdate frames for a task. Fetches the token before connecting and
 * passes it as `?token=`. If the backend closes with 4401 the token is re-read
 * and the socket reconnected once. `onError` gets a human-readable message.
 * Returns an unsubscribe function (safe to call before the socket opens).
 */
export function watchTask(
  taskId: string,
  onUpdate: (update: TaskUpdate) => void,
  onError?: (message: string) => void
): () => void {
  let ws: WebSocket | null = null
  let closedByUser = false
  let finished = false
  let retried = false

  const connect = async (refresh: boolean): Promise<void> => {
    const info = refresh ? await getBackendInfo(true) : await whenSettled()
    if (closedByUser) return
    const token = info.token
    if (!token) {
      onError?.(AUTH_ERROR_MESSAGE)
      return
    }
    const sock = new WebSocket(`${info.wsUrl}/api/ws/${taskId}?token=${encodeURIComponent(token)}`)
    ws = sock
    sock.onmessage = (e) => {
      let update: TaskUpdate
      try {
        update = JSON.parse(e.data)
      } catch {
        return // ignore malformed frames
      }
      if (update.status === 'done' || update.status === 'failed') finished = true
      onUpdate(update)
    }
    sock.onclose = (e) => {
      if (closedByUser || finished) return
      if (e.code === 4401) {
        if (!retried) {
          retried = true
          void connect(true)
        } else {
          onError?.(AUTH_ERROR_MESSAGE)
        }
        return
      }
      onError?.('Steadesk lost track of this task, so its last steps are missing here.')
    }
  }

  void connect(false)
  return () => {
    closedByUser = true
    ws?.close()
  }
}

export type LiveScreenshot =
  | { ok: true; blob: Blob }
  | { ok: false; status: number; detail?: string }

/**
 * One live JPEG of the desktop (`GET /api/screenshot`, Bearer auth). The
 * caller owns the blob (make an object URL and revoke it). A 503 means the
 * capture failed — on macOS usually a missing Screen Recording permission.
 */
export async function fetchLiveScreenshot(
  width = 960,
  quality = 70,
  signal?: AbortSignal
): Promise<LiveScreenshot> {
  const res = await authFetch(`/api/screenshot?width=${width}&quality=${quality}`, {
    signal,
    cache: 'no-store'
  })
  if (res.ok) return { ok: true, blob: await res.blob() }
  const body = await res.json().catch(() => null)
  return {
    ok: false,
    status: res.status,
    detail: typeof body?.detail === 'string' ? body.detail : undefined
  }
}

/**
 * <img> URL for a step's saved frame. Images can't send headers, so the token
 * goes in `?token=` (like the WebSocket URL). Uses the cached backend info —
 * frames only render once the backend is ready.
 */
export function frameUrl(sessionId: string, frame: string): string {
  const info = cachedInfo ?? FALLBACK
  const token = info.token ? `?token=${encodeURIComponent(info.token)}` : ''
  return `${info.baseUrl}/api/sessions/${encodeURIComponent(sessionId)}/frames/${encodeURIComponent(frame)}${token}`
}

// ── Session persistence ─────────────────────────────────────

export async function fetchSessions(): Promise<SessionMeta[]> {
  const res = await authFetch(`/api/sessions`)
  if (!res.ok) return []
  return res.json()
}

export async function fetchSession(
  sessionId: string
): Promise<{ session: SessionMeta; transcript: unknown[] }> {
  const res = await authFetch(`/api/sessions/${sessionId}`)
  if (!res.ok) throw new Error('Session not found')
  return res.json()
}

export async function deleteSession(sessionId: string): Promise<void> {
  const res = await authFetch(`/api/sessions/${sessionId}`, { method: 'DELETE' })
  if (!res.ok && res.status !== 404) throw new Error(`Couldn't delete the chat (${res.status})`)
}

export async function renameSession(sessionId: string, title: string): Promise<void> {
  const res = await authFetch(`/api/sessions/${sessionId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title })
  })
  if (!res.ok) throw new Error(`Couldn't rename the chat (${res.status})`)
}

/** Chats that contain the text, with the place it was found. */
export async function searchChats(text: string): Promise<{ id: string; snippet: string }[]> {
  const res = await authFetch(`/api/search?q=${encodeURIComponent(text)}`)
  if (!res.ok) throw await failure(res, "Couldn't search your chats.")
  return (await res.json()).results
}

export interface ActivityEntry {
  session_id: string
  chat: string
  type: 'step' | 'approval'
  time: string
  action?: AgentAction
  is_error?: boolean
  /** 'write' when it could change something */
  tier?: string | null
  approval?: { decision: string; summary: string }
}

export async function fetchActivity(limit: number): Promise<ActivityEntry[]> {
  const res = await authFetch(`/api/activity?limit=${limit}`)
  if (!res.ok) throw await failure(res, "Couldn't load the activity.")
  return (await res.json()).entries
}

/** A file change made through Steadesk's own file tool. */
export interface ChangeEntry {
  id: string
  task_id: string
  action: 'move' | 'copy' | 'trash' | 'make_folder' | 'write'
  from: string | null
  to: string | null
  undone?: boolean
  can_undo: boolean
}

export async function fetchChanges(sessionId: string): Promise<ChangeEntry[]> {
  const res = await authFetch(`/api/sessions/${encodeURIComponent(sessionId)}/changes`)
  if (!res.ok) throw await failure(res, "Couldn't load the changed files.")
  return (await res.json()).changes
}

export async function undoChanges(
  sessionId: string,
  ids: string[]
): Promise<{ failed: { id: string; error: string }[]; changes: ChangeEntry[] }> {
  const res = await authFetch(`/api/sessions/${encodeURIComponent(sessionId)}/changes/undo`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ids })
  })
  if (!res.ok) throw await failure(res, "Couldn't undo this.")
  return res.json()
}

// ── Saved tasks ─────────────────────────────────────────

export interface Schedule {
  /** 0 = Monday */
  days: number[]
  /** HH:MM, local time */
  time: string
}

export interface SavedTaskInput {
  title: string
  query: string
  schedule: Schedule | null
}

export interface SavedTask extends SavedTaskInput {
  id: string
  /** Local times without a zone */
  next_run: string | null
  last_run: string | null
  /** It was due then, but Steadesk was closed or busy */
  missed: string | null
}

async function savedTasks<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const res = await authFetch(`/api/saved-tasks${path}`, {
    method,
    ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {})
  })
  if (!res.ok) throw await failure(res, "Couldn't save that.")
  return res.status === 204 ? (undefined as T) : res.json()
}

export const fetchSavedTasks = (): Promise<SavedTask[]> => savedTasks('')
export const addSavedTask = (input: SavedTaskInput): Promise<SavedTask> =>
  savedTasks('', 'POST', input)
export const changeSavedTask = (id: string, input: SavedTaskInput): Promise<SavedTask> =>
  savedTasks(`/${id}`, 'PATCH', input)
export const removeSavedTask = (id: string): Promise<void> => savedTasks(`/${id}`, 'DELETE')
/** A due task was started, came too late, or was turned down: plan the next time. */
export const settleSavedTask = (
  id: string,
  outcome: 'started' | 'missed' | 'skipped'
): Promise<SavedTask> => savedTasks(`/${id}/settle`, 'POST', { outcome })

// ── Connectors ──────────────────────────────────────────

export interface ConnectorTool {
  name: string
  description: string
}

export interface ConnectorStatus {
  id: string
  name: string
  auth_type: string
  connected: boolean
  tools: ConnectorTool[]
  /** Settings the backend needs in .env before this can connect */
  missing?: string[]
  /** Why the last attempt failed */
  error?: string | null
  token_label?: string
  token_url?: string
  token_hint?: string
}

export async function fetchConnectors(): Promise<ConnectorStatus[]> {
  const res = await authFetch(`/api/connectors/`)
  if (!res.ok) throw new Error(`Couldn't load connectors (${res.status})`)
  return res.json()
}

export async function connectConnector(
  id: string,
  apiKey?: string
): Promise<{ connected?: boolean; auth_url?: string; tools?: ConnectorTool[] }> {
  const res = await authFetch(`/api/connectors/${id}/connect`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ api_key: apiKey ?? null })
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail || res.statusText)
  }
  return res.json()
}

export async function disconnectConnector(id: string): Promise<void> {
  const res = await authFetch(`/api/connectors/${id}`, { method: 'DELETE' })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail || res.statusText)
  }
}

// ── Models ──────────────────────────────────────────────

export interface ModelOption {
  id: string
  label: string
}

export interface ModelsResponse {
  provider: string
  default: string
  models: ModelOption[]
}

/** The backend works, but no provider has an API key yet. */
export class NoModelsError extends Error {
  constructor() {
    super('No models available')
    this.name = 'NoModelsError'
  }
}

/** Throws NoModelsError when nothing is set up, or another error if the request fails. */
export async function fetchModels(): Promise<ModelsResponse> {
  const res = await authFetch(`/api/models`)
  if (!res.ok) throw new Error(`Failed to load models: ${res.statusText}`)
  const data = (await res.json()) as ModelsResponse
  if (!Array.isArray(data?.models) || data.models.length === 0) {
    throw new NoModelsError()
  }
  return data
}

// ── API keys ────────────────────────────────────────────

/** A model provider and whether it has a key. The key itself never comes back. */
export interface KeyProvider {
  id: string
  label: string
  key_url: string
  configured: boolean
  /** Last four characters, to tell keys apart */
  ending: string | null
  /** Set outside Steadesk, so it can't be changed here */
  from_environment: boolean
}

async function failure(res: Response, fallback: string): Promise<Error> {
  const body = await res.json().catch(() => null)
  return new Error(typeof body?.detail === 'string' ? body.detail : fallback)
}

export async function fetchKeys(): Promise<KeyProvider[]> {
  const res = await authFetch('/api/keys')
  if (!res.ok) throw await failure(res, "Couldn't load your API keys.")
  return (await res.json()).providers
}

/** Resolves to false when the key was saved but couldn't be checked; throws if it was refused. */
export async function saveKey(provider: string, apiKey: string): Promise<boolean> {
  const res = await authFetch(`/api/keys/${encodeURIComponent(provider)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ api_key: apiKey })
  })
  if (!res.ok) throw await failure(res, "Couldn't save the key.")
  return (await res.json()).verified
}

export async function removeKey(provider: string): Promise<void> {
  const res = await authFetch(`/api/keys/${encodeURIComponent(provider)}`, { method: 'DELETE' })
  if (!res.ok) throw await failure(res, "Couldn't remove the key.")
}

// ── Settings the backend enforces ───────────────────────

export interface BackendSettings {
  blocked_apps: string[]
  blocked_folders: string[]
  blocked_sites: string[]
  pause_on_mouse: boolean
  /** 0 keeps replay pictures until their chat is deleted */
  replay_days: number
}

export async function fetchSettings(): Promise<BackendSettings> {
  const res = await authFetch('/api/settings')
  if (!res.ok) throw await failure(res, "Couldn't load your settings.")
  return res.json()
}

export async function changeSettings(changes: Partial<BackendSettings>): Promise<BackendSettings> {
  const res = await authFetch('/api/settings', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(changes)
  })
  if (!res.ok) throw await failure(res, "Couldn't save that.")
  return res.json()
}

// ── System (macOS permissions) ──────────────────────────

export interface SystemPermission {
  id: string
  label: string
  description: string
  granted: boolean
  settings_url: string
}

export interface PermissionsResponse {
  platform: string
  permissions: SystemPermission[]
}

export async function fetchPermissions(): Promise<PermissionsResponse> {
  const res = await authFetch('/api/system/permissions')
  if (!res.ok) throw new Error(`Couldn't check permissions (${res.status})`)
  return res.json()
}

/** Ask macOS to show its permission prompt (may do nothing if denied before). */
export async function requestPermission(id: string): Promise<void> {
  const res = await authFetch(`/api/system/permissions/${encodeURIComponent(id)}/request`, {
    method: 'POST'
  })
  if (!res.ok) throw new Error(`Couldn't request permission (${res.status})`)
}
