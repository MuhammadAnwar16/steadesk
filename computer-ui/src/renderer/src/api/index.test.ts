import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { BackendInfo } from './index'

// The client reads `window.windowAPI` at import time, so each test stubs it
// and imports a fresh copy of the module (its backend-info cache is module state).

const READY: BackendInfo = {
  baseUrl: 'http://127.0.0.1:5555',
  wsUrl: 'ws://127.0.0.1:5555',
  token: 'tok/en+1',
  status: 'ready',
  mode: 'managed'
}

let getBackendInfo: ReturnType<typeof vi.fn>
let fetchMock: ReturnType<typeof vi.fn>

async function loadApi(): Promise<typeof import('./index')> {
  vi.resetModules()
  return import('./index')
}

function response(status: number, body?: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' }
  })
}

beforeEach(() => {
  getBackendInfo = vi.fn(async () => READY)
  fetchMock = vi.fn(async () => response(200, {}))
  vi.stubGlobal('window', {
    windowAPI: {
      getBackendInfo,
      onBackendStatus: vi.fn(() => () => {})
    }
  })
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('buildTaskPayload', () => {
  it('sends budget_usd only when a budget is set', async () => {
    const { buildTaskPayload } = await loadApi()
    expect(buildTaskPayload('hi', { budgetUsd: 0.5 })).toHaveProperty('budget_usd', 0.5)
    expect(buildTaskPayload('hi', { budgetUsd: null })).not.toHaveProperty('budget_usd')
    expect(buildTaskPayload('hi', { budgetUsd: 0 })).not.toHaveProperty('budget_usd')
    expect(buildTaskPayload('hi')).not.toHaveProperty('budget_usd')
  })

  it('maps the session and defaults trust mode to off', async () => {
    const { buildTaskPayload } = await loadApi()
    expect(
      buildTaskPayload('open mail', { model: 'm1', sessionId: 's1', trustMode: true })
    ).toEqual({
      query: 'open mail',
      model: 'm1',
      session_id: 's1',
      trust_mode: true
    })
    const fresh = buildTaskPayload('q', { sessionId: null })
    expect(fresh.session_id).toBeUndefined()
    expect(fresh.trust_mode).toBe(false)
  })

  it('survives JSON encoding without stray keys', async () => {
    const { buildTaskPayload } = await loadApi()
    expect(JSON.parse(JSON.stringify(buildTaskPayload('q', { budgetUsd: 2 })))).toEqual({
      query: 'q',
      trust_mode: false,
      budget_usd: 2
    })
  })
})

describe('frameUrl', () => {
  it('puts the token in the query string once the backend info is known', async () => {
    const api = await loadApi()
    await api.getBackendInfo()
    expect(api.frameUrl('sess 1', 'step 3.jpg')).toBe(
      'http://127.0.0.1:5555/api/sessions/sess%201/frames/step%203.jpg?token=tok%2Fen%2B1'
    )
  })

  it('has no token before the backend info is loaded', async () => {
    const api = await loadApi()
    expect(api.frameUrl('s', 'f.jpg')).toBe('http://127.0.0.1:8000/api/sessions/s/frames/f.jpg')
  })
})

describe('authenticated requests', () => {
  it('send the token as a Bearer header, never in the URL', async () => {
    const api = await loadApi()
    fetchMock.mockResolvedValueOnce(response(200, { task_id: 't1', session_id: 's1' }))
    await api.startTask(api.buildTaskPayload('hello', { budgetUsd: 1 }))

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('http://127.0.0.1:5555/api/tasks')
    expect(url).not.toContain('token')
    expect(new Headers(init.headers).get('Authorization')).toBe('Bearer tok/en+1')
    expect(new Headers(init.headers).get('Content-Type')).toBe('application/json')
    expect(JSON.parse(init.body as string)).toEqual({
      query: 'hello',
      trust_mode: false,
      budget_usd: 1
    })
  })

  it('fetch the live screenshot with the Bearer header', async () => {
    const api = await loadApi()
    fetchMock.mockResolvedValueOnce(new Response(new Blob(['jpeg']), { status: 200 }))
    const shot = await api.fetchLiveScreenshot()
    expect(shot.ok).toBe(true)
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('http://127.0.0.1:5555/api/screenshot?width=960&quality=70')
    expect(new Headers(init.headers).get('Authorization')).toBe('Bearer tok/en+1')
  })

  it('report a failed screenshot with its detail', async () => {
    const api = await loadApi()
    fetchMock.mockResolvedValueOnce(response(503, { detail: 'no permission' }))
    expect(await api.fetchLiveScreenshot()).toEqual({
      ok: false,
      status: 503,
      detail: 'no permission'
    })
  })

  it('re-read the token once after a 401 and retry', async () => {
    const api = await loadApi()
    getBackendInfo
      .mockResolvedValueOnce({ ...READY, token: 'old' })
      .mockResolvedValueOnce({ ...READY, token: 'new' })
    fetchMock.mockResolvedValueOnce(response(401)).mockResolvedValueOnce(response(200, []))

    await expect(api.fetchSessions()).resolves.toEqual([])
    const tokens = fetchMock.mock.calls.map(([, init]) =>
      new Headers((init as RequestInit).headers).get('Authorization')
    )
    expect(tokens).toEqual(['Bearer old', 'Bearer new'])
  })

  it('throw AuthError when the retry is still unauthorised', async () => {
    const api = await loadApi()
    fetchMock.mockResolvedValue(response(401))
    await expect(api.fetchSessions()).rejects.toBeInstanceOf(api.AuthError)
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('throw AuthError without calling the backend when there is no token', async () => {
    const api = await loadApi()
    getBackendInfo.mockResolvedValue({ ...READY, token: null })
    await expect(api.fetchSessions()).rejects.toThrow(api.AUTH_ERROR_MESSAGE)
    expect(fetchMock).not.toHaveBeenCalled()
  })
})

describe('respondToApproval', () => {
  it.each([
    [204, 'ok'],
    [409, 'already-resolved'],
    [404, 'unknown']
  ])('maps HTTP %d to %s', async (status, expected) => {
    const api = await loadApi()
    fetchMock.mockResolvedValueOnce(new Response(null, { status }))
    await expect(api.respondToApproval('t 1', 'a/1', 'approve')).resolves.toBe(expected)
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('http://127.0.0.1:5555/api/tasks/t%201/approvals/a%2F1')
    expect(JSON.parse(init.body as string)).toEqual({ decision: 'approve' })
  })

  it('throws on other failures', async () => {
    const api = await loadApi()
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 500 }))
    await expect(api.respondToApproval('t', 'a', 'deny')).rejects.toThrow('(500)')
  })
})

describe('fetchModels', () => {
  it('rejects an empty model list', async () => {
    const api = await loadApi()
    fetchMock.mockResolvedValueOnce(response(200, { provider: 'x', default: 'a', models: [] }))
    await expect(api.fetchModels()).rejects.toThrow('No models available')
  })
})
