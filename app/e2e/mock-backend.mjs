// Fake Steadesk backend for the e2e smoke test. No dependencies, no model calls.
//
// The app spawns it through STEADESK_BACKEND_CMD and passes STEADESK_PORT and
// STEADESK_TOKEN, exactly as it does for the real Python backend. Every task
// runs the same script over the WebSocket:
//   step 1 → approval request → (POST approve) → step 2 → done with a result + usage.
import http from 'node:http'
import { createHash } from 'node:crypto'
import { writeFileSync } from 'node:fs'
import { join } from 'node:path'

const PORT = Number(process.env.STEADESK_PORT || 8000)
const TOKEN = process.env.STEADESK_TOKEN
if (!TOKEN) {
  console.error('mock-backend: STEADESK_TOKEN is required')
  process.exit(1)
}

const RESULT = 'All done: the **e2e** report is ready.'
const APPROVAL = {
  id: 'ap1',
  tool: 'shell',
  tier: 'write',
  summary: 'rm ~/Desktop/old-report.txt',
  reason: 'Deletes a file',
  args: { command: 'rm ~/Desktop/old-report.txt' },
  changes: [{ path: '~/Desktop/old-report.txt' }]
}

const usage = (calls) => ({
  model: 'mock-model',
  llm_calls: calls,
  input_tokens: 4000 * calls,
  output_tokens: 300 * calls,
  cache_read_tokens: 0,
  cache_write_tokens: 0,
  total_tokens: 4300 * calls,
  cache_hit_rate: 0,
  cost_usd: 0.0123 * calls,
  cost_estimated: false,
  budget_usd: null
})

const wait = (ms) => new Promise((r) => setTimeout(r, ms))
const sockets = new Map() // task_id -> send(frame)
const pending = new Map() // task_id -> approval id
let taskSeq = 0
const plans = new Map() // task_id -> wants a plan first
const saved = JSON.parse(process.env.MOCK_SAVED ?? '[]')
const PLAN = {
  id: 'plan1',
  tool: 'plan',
  tier: 'write',
  summary: '1. Look at the files on the Desktop\n2. Delete old-report.txt',
  can_always: false
}
const changes = [
  {
    id: 'c1',
    action: 'move',
    from: '/Users/you/Desktop/plan.txt',
    to: '/Users/you/Documents/plan.txt',
    can_undo: true
  },
  {
    id: 'c2',
    action: 'trash',
    from: '/Users/you/Desktop/old-report.txt',
    to: '/Users/you/.Trash/old-report.txt',
    can_undo: true
  }
]
const settings = {
  blocked_apps: ['1Password'],
  blocked_folders: [],
  blocked_sites: [],
  pause_on_mouse: true,
  replay_days: 0
}
let key = process.env.MOCK_KEY ?? 'sk-ant-mock-key-0000' // '' = first run, no key yet

const keyStatus = (id, label) => ({
  id,
  label,
  key_url: 'https://example.com/keys',
  configured: id === 'anthropic' && !!key,
  ending: id === 'anthropic' && key ? key.slice(-4) : null,
  from_environment: false
})

// ── HTTP ─────────────────────────────────────────────────────────────────────

const server = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://127.0.0.1')
  const path = url.pathname.replace(/\/$/, '')
  const json = (body, status = 200) => {
    res.writeHead(status, { 'Content-Type': 'application/json' })
    res.end(JSON.stringify(body))
  }
  const empty = (status) => {
    res.writeHead(status)
    res.end()
  }

  // The renderer calls from a file:// page, so CORS preflights happen.
  res.setHeader('Access-Control-Allow-Origin', '*')
  res.setHeader('Access-Control-Allow-Headers', 'Authorization, Content-Type')
  res.setHeader('Access-Control-Allow-Methods', 'GET, POST, PATCH, DELETE')
  if (req.method === 'OPTIONS') return empty(204)
  if (req.headers.authorization !== `Bearer ${TOKEN}` && url.searchParams.get('token') !== TOKEN) {
    return json({ detail: 'unauthorized' }, 401)
  }

  let body = ''
  req.on('data', (chunk) => (body += chunk))
  req.on('end', () => {
    console.log(req.method, path)
    if (path === '/api/health')
      return json({ status: 'ok', version: 'e2e-mock', platform: process.platform })
    if (path === '/api/models') {
      return json({
        provider: 'mock',
        default: 'mock-model',
        models: key ? [{ id: 'mock-model', label: 'Mock model' }] : []
      })
    }
    if (path === '/api/settings') {
      if (req.method === 'PATCH') Object.assign(settings, JSON.parse(body))
      return json(settings)
    }
    if (path === '/api/keys') {
      return json({
        providers: [keyStatus('anthropic', 'Anthropic (Claude)'), keyStatus('openai', 'OpenAI')]
      })
    }
    if (path === '/api/keys/anthropic' && req.method === 'POST') {
      const sent = JSON.parse(body).api_key
      if (sent.includes('wrong'))
        return json({ detail: "Anthropic (Claude) didn't accept this key." }, 400)
      key = sent
      return json({ provider: keyStatus('anthropic', 'Anthropic (Claude)'), verified: true })
    }
    if (path === '/api/keys/anthropic' && req.method === 'DELETE') {
      key = ''
      return empty(204)
    }
    if (path === '/api/system/permissions')
      return json({
        platform: process.platform,
        permissions: JSON.parse(process.env.MOCK_PERMISSIONS ?? '[]')
      })
    if (path === '/api/sessions') {
      const now = new Date().toISOString()
      const chat = { id: 's-e2e', title: 'Tidy up my desktop', created_at: now, updated_at: now }
      return json(taskSeq ? [{ ...chat, status: 'running' }] : [])
    }
    if (path === '/api/sessions/s-e2e' && req.method === 'GET') {
      return json({ session: {}, transcript: [{ type: 'user', content: 'Tidy up my desktop' }] })
    }
    if (path === '/api/sessions/s-e2e/changes')
      return json({ changes: changes.map((c) => ({ ...c, task_id: `t${taskSeq}` })) })
    if (path === '/api/sessions/s-e2e/changes/undo') {
      for (const c of changes)
        if (JSON.parse(body).ids.includes(c.id)) Object.assign(c, { undone: true, can_undo: false })
      return json({
        failed: [],
        changes: changes.map((c) => ({ ...c, task_id: `t${taskSeq}` }))
      })
    }
    if (path === '/api/search')
      return json({
        results: 'quarterly'.includes(url.searchParams.get('q'))
          ? [{ id: 's-e2e', snippet: '…the quarterly report is ready' }]
          : []
      })
    if (path === '/api/activity') {
      const time = new Date().toISOString()
      const row = { session_id: 's-e2e', chat: 'Tidy up my desktop', time }
      const step = (command, tier) => ({
        ...row,
        type: 'step',
        tier,
        action: { name: 'shell', params: { command } }
      })
      return json({
        entries: [
          step('rm ~/Desktop/old-report.txt', 'write'),
          {
            ...row,
            type: 'approval',
            approval: { decision: 'approve', summary: 'rm ~/Desktop/old-report.txt' }
          },
          step('ls ~/Desktop', 'read')
        ]
      })
    }
    if (path === '/api/attachments') return json({ path: '/tmp/pasted.png', name: 'pasted.png' })
    if (path === '/api/saved-tasks') {
      if (req.method === 'GET') return json(saved)
      const task = { ...JSON.parse(body), id: `saved${saved.length}`, next_run: null }
      saved.push(task)
      return json(task)
    }
    const savedTask = path.match(/^\/api\/saved-tasks\/(\w+)(\/settle)?$/)
    if (savedTask) {
      const at = saved.findIndex((t) => t.id === savedTask[1])
      if (req.method === 'DELETE') {
        saved.splice(at, 1)
        return empty(204)
      }
      if (savedTask[2]) Object.assign(saved[at], { next_run: null, missed: null })
      else Object.assign(saved[at], JSON.parse(body))
      return json(saved[at])
    }
    if (path === '/api/connectors') return json(JSON.parse(process.env.MOCK_CONNECTORS ?? '[]'))
    if (path === '/api/screenshot') return json({ detail: 'no screen in the e2e mock' }, 503)

    if (path === '/api/tasks' && req.method === 'POST') {
      const id = `t${++taskSeq}`
      console.log('start task', id, body)
      plans.set(id, !!JSON.parse(body).plan_first)
      return json({ task_id: id, session_id: 's-e2e' })
    }

    const pause = path.match(/^\/api\/tasks\/(\w+)\/(pause|resume)$/)
    if (pause && req.method === 'POST') {
      sockets.get(pause[1])?.({ type: 'paused', paused: pause[2] === 'pause', reason: null })
      return empty(204)
    }

    const message = path.match(/^\/api\/tasks\/(\w+)\/messages$/)
    if (message) {
      sockets.get(message[1])?.({ type: 'message', message: JSON.parse(body).text })
      return empty(204)
    }

    const approval = path.match(/^\/api\/tasks\/(\w+)\/approvals\/(\w+)$/)
    if (approval && req.method === 'POST') {
      const [, taskId, approvalId] = approval
      if (pending.get(taskId) !== approvalId) return empty(409)
      pending.delete(taskId)
      empty(204)
      if (approvalId === PLAN.id) {
        const send = sockets.get(taskId)
        const answer = JSON.parse(body)
        send({ type: 'approval_resolved', approval: { id: PLAN.id, ...answer } })
        if (answer.decision === 'approve') runTask(taskId, send)
        else send({ type: 'done', status: 'done', result: 'You turned down the plan.' })
        return
      }
      finishTask(taskId, JSON.parse(body || '{}').decision ?? 'approve')
      return
    }
    if (/^\/api\/tasks\/\w+$/.test(path) && req.method === 'DELETE') return empty(204)

    json({ detail: 'not found' }, 404)
  })
})

async function runTask(taskId, send) {
  for (const delta of ['Let me ', 'look first.']) {
    send({ type: 'delta', delta })
    await wait(500) // time for the test to open the plan before the step arrives
  }
  send({
    type: 'step',
    step: {
      id: '1',
      stepNumber: 1,
      thought: 'Let me look first.',
      action: { name: 'shell', params: { command: 'ls ~/Desktop' } },
      observation: 'old-report.txt',
      frame: null
    }
  })
  send({ type: 'usage', usage: usage(1) })
  pending.set(taskId, APPROVAL.id)
  send({ type: 'approval_request', approval: APPROVAL })
}

async function finishTask(taskId, decision) {
  const send = sockets.get(taskId) ?? (() => {})
  await wait(100)
  send({ type: 'approval_resolved', approval: { id: APPROVAL.id, decision } })
  send({
    type: 'step',
    step: {
      id: '2',
      stepNumber: 2,
      action: { name: 'shell', params: APPROVAL.args },
      observation: decision === 'deny' ? 'skipped' : 'removed',
      frame: null
    }
  })
  send({ type: 'usage', usage: usage(2) })
  await wait(100)
  send({ type: 'done', status: 'done', result: RESULT, usage: usage(2) })
}

// ── Minimal WebSocket server (RFC 6455, server → client text frames only) ────

function wsFrame(opcode, payload) {
  const len = payload.length
  const head =
    len < 126
      ? Buffer.from([0x80 | opcode, len])
      : len < 65536
        ? Buffer.from([0x80 | opcode, 126, len >> 8, len & 0xff])
        : Buffer.concat([Buffer.from([0x80 | opcode, 127]), bigLength(len)])
  return Buffer.concat([head, payload])
}

function bigLength(len) {
  const b = Buffer.alloc(8)
  b.writeBigUInt64BE(BigInt(len))
  return b
}

server.on('upgrade', (req, socket) => {
  const url = new URL(req.url, 'http://127.0.0.1')
  const taskId = url.pathname.split('/').pop()
  const key = req.headers['sec-websocket-key']
  if (url.searchParams.get('token') !== TOKEN || !key) return socket.destroy()

  const accept = createHash('sha1')
    .update(key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11')
    .digest('base64')
  socket.write(
    'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n' +
      `Sec-WebSocket-Accept: ${accept}\r\n\r\n`
  )

  let open = true
  const close = () => {
    if (!open) return
    open = false
    sockets.delete(taskId)
    socket.end(wsFrame(0x8, Buffer.alloc(0)))
  }
  // Client frames are only ever a close (opcode 8) here.
  socket.on('data', (data) => {
    if ((data[0] & 0x0f) === 0x8) close()
  })
  socket.on('close', () => (open = false))
  socket.on('error', () => (open = false))

  const send = (frame) => {
    if (open)
      socket.write(
        wsFrame(0x1, Buffer.from(JSON.stringify({ task_id: taskId, status: 'running', ...frame })))
      )
  }
  sockets.set(taskId, send)
  console.log('ws connected', taskId)
  if (plans.get(taskId)) {
    pending.set(taskId, PLAN.id)
    send({ type: 'approval_request', approval: PLAN })
  } else runTask(taskId, send)
})

server.listen(PORT, '127.0.0.1', () => {
  console.log(`e2e mock backend on 127.0.0.1:${PORT} (pid ${process.pid})`)
  // Lets the test runner kill us if the app fails to.
  if (process.env.STEADESK_HOME)
    writeFileSync(join(process.env.STEADESK_HOME, 'mock.pid'), String(process.pid))
})
for (const sig of ['SIGTERM', 'SIGINT']) process.on(sig, () => process.exit(0))
