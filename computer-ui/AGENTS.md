# Steadesk desktop app: developer guide

## What this repo is
Electron desktop app (Windows + macOS) — the GUI for the **Steadesk AI agent**. The agent runs on a separate Python backend (`../computer-agent/`), which the main process launches itself (see **Backend process**). This repo is the frontend only.

## Stack
- **Electron 39** + **electron-vite 5** (multi-page: `index.html` + `spotlight.html`)
- **React 19** + **TypeScript 5.9**
- **Plain CSS**: tokens in `assets/tokens.css`, component classes in `assets/app.css`
- **react-markdown** for rendering LLM markdown output

## Design rules
- Every colour, radius and duration comes from `tokens.css`. Don't put raw colours in components; inline `style` only for one-off layout.
- `--signal` (the warm light) means one thing: **Steadesk is waiting for you** (plus the budget bar near its limit). Never use it for decoration, hover or errors (`--danger`).
- System fonts only. No remote fonts, images or scripts; the CSP enforces it.
- Text contrast is at least 4.5:1 in both themes. Motion only shows a change of state and respects `prefers-reduced-motion`.
- Copy: plain, says what happened and what to do next. Sentence case.

## Project structure
```
src/
├── main/index.ts              # Windows (per-OS chrome), IPC, quit cleanup. macOS: closing hides the window
├── main/menu.ts               # Application menu + shortcuts → `menu:command` to the renderer
├── main/windowState.ts        # Remembers size/position in userData/window.json
├── main/backend.ts            # Backend process manager: spawn, free port + token, health poll, log, kill tree
├── main/controlBar.ts         # Always-on-top bar and the global stop shortcut, only while a task runs
├── main/updates.ts            # electron-updater; off unless the packaged app has app-update.yml
├── main/migrate.ts            # Carries settings over from the app's old name
├── preload/index.ts           # windowAPI (IPC bridge); `STEADESK_USER_NAME` overrides the greeting name
└── renderer/
    ├── index.html             # CSP, theme set before first paint
    ├── spotlight.html, bar.html  # Quick-entry window, control bar
    └── src/
        ├── App.tsx            # Shell: sidebar + title bar + home / chat / connectors, dialogs, menu commands
        ├── api/index.ts       # HTTP + WebSocket client (dynamic base URL from main)
        ├── context/ThemeContext.tsx, hooks/useTheme.ts   # mode: system | light | dark (localStorage `steadesk-theme`)
        ├── hooks/
        │   ├── useSession.ts     # Chats + the running task (see below)
        │   ├── useAttachments.ts, useChatSearch.ts, useSavedTasks.ts, useUpdates.ts, usePermissions.ts, useKeys.ts
        │   ├── useAlerts.ts      # Notifications when the window isn't focused
        │   ├── useBackend.ts     # starting / ready / failed + retry
        │   └── useLiveScreen.ts  # /api/screenshot polling → object URLs
        ├── utils/
        │   ├── turn.ts           # Pure logic: LiveTurn, applyUpdate(frame), transcript → turns, buildSegments
        │   ├── actionLabels.ts   # describeAction: past-tense verb + detail for a step
        │   ├── sessions.ts       # Date groups, search, cost and tooltip for the sidebar
        │   ├── diff.ts, activityLog.ts, schedule.ts, taskState.ts, keys.ts
        │   ├── usage.ts          # Token/$ formatting, budgets, frameForStep
        │   ├── platform.ts       # IS_MAC, shortcut labels
        │   └── greeting.ts, connectorMeta.ts
        └── components/
            ├── Menu.tsx, Dialog.tsx, ConfirmDialog.tsx, CopyButton.tsx   # Shared building blocks
            ├── Sidebar.tsx       # New task, connectors, search, chats by date, settings
            ├── Home.tsx, Composer.tsx, TaskOptions.tsx   # Start screen, message box, model / approval / budget menus
            ├── Feed.tsx          # Conversation; follows new content only while you are at the end
            ├── Activity.tsx      # Step rows that open to show command + result
            ├── ApprovalCard.tsx, Prose.tsx, UsageDisplay.tsx, LiveView.tsx, ReplayViewer.tsx
            ├── PlanCard.tsx, ChangePreview.tsx, TurnChanges.tsx   # Editable plan, what an approval changes, undo
            ├── Welcome.tsx, SavedTasksPage.tsx, ActivityPage.tsx, PrivacySettings.tsx, UpdateSettings.tsx, ControlBar.tsx
            ├── KeySetup.tsx (first run), KeySettings.tsx, KeyForm.tsx, Segmented.tsx   # API keys
            ├── SettingsDialog.tsx, ConnectorsPage.tsx, PermissionsOnboarding.tsx, BackendStatusCard.tsx
            └── SpotlightInput.tsx, WindowControls.tsx (Windows/Linux)
e2e/
├── smoke.mjs                  # Electron smoke test (playwright-core `_electron`) against the built app
└── mock-backend.mjs           # Dependency-free fake backend (HTTP + minimal WebSocket) spawned via STEADESK_BACKEND_CMD
.github/workflows/ci.yml       # CI: macOS + Windows → lint, typecheck, unit tests, build, e2e
```
Unit tests sit next to the code as `*.test.ts` (`src/renderer/src/utils/`, `src/renderer/src/api/`, `src/main/backend.test.ts`).

## Backend API (127.0.0.1:<dynamic port>)
```
GET    /api/health                   → { status: 'ok', version, platform }  (polled by main until 200)
GET    /api/system/permissions        → { platform, permissions[{ id, label, description, granted, settings_url }] }  ([] on Windows)
POST   /api/system/permissions/:id/request → 204  asks macOS to show its prompt (no-op if denied before)
GET    /api/models                   → { provider, default, models[] }  models with a configured key
GET    /api/keys                     → { providers[{ id, label, key_url, configured, ending, from_environment }] }  never the key itself
POST   /api/keys/:provider           → { provider, verified }  body { api_key }; 400 {detail} if malformed or refused, 409 if set in the environment
DELETE /api/keys/:provider           → 204 (409 if set in the environment)
POST   /api/tasks                    → { task_id, session_id }   start a new task (body: query, model?, session_id?, trust_mode?, plan_first?, attachments?, budget_usd? (0 < x ≤ 1000))
POST   /api/tasks/:id/approvals/:aid → 204 (409 already resolved, 404 unknown)  body: { decision: approve|deny|always, text? (edited plan) }
DELETE /api/tasks/:id                 → stop a running task
POST   /api/tasks/:id/pause | resume | messages { text }   (messages: 409 once the task is ending → back to the draft)
POST   /api/attachments, GET /api/search?q=, GET /api/activity
GET    /api/sessions/:id/changes, POST /api/sessions/:id/changes/undo
       /api/saved-tasks (GET, POST, PATCH, DELETE, POST /:id/settle), GET|PATCH /api/settings
WS     /api/ws/:id                    → stream TaskUpdate frames
GET    /api/screenshot?width=960&quality=70 → live desktop JPEG (503 {detail} when capture fails, e.g. no Screen Recording)
GET    /api/sessions                  → list all sessions (for sidebar; entries may carry usage {total_tokens, cost_usd, tasks, cost_partial})
GET    /api/sessions/:id              → load session metadata + transcript (step entries carry `frame`, result/error entries carry `usage`)
GET    /api/sessions/:id/frames/:name → a step's saved JPEG (≤1280px); <img> passes ?token=
DELETE /api/sessions/:id              → delete session
GET    /api/connectors                → list all connectors with status + tools
POST   /api/connectors/:id/connect   → connect (token in body, or returns auth_url; 409 if settings are missing)
DELETE /api/connectors/:id            → disconnect + remove credentials
GET    /api/connectors/:id/tools      → list tools from connected MCP server
```

WebSocket frame types:
```ts
{ task_id, type: 'delta', status, delta: string }      // streaming text chunk
{ task_id, type: 'step',  status, step: AgentStep }     // tool call result
{ task_id, type: 'usage', status, usage: TaskUsage }    // after every model call; latest replayed on late attach
{ task_id, type: 'done',  status, result?, error?, usage? }  // task finished (usage may be null)
{ task_id, type: 'error', status, error }                // backend error
{ task_id, type: 'approval_request',  status, approval: { id, tool, summary, args, reason, tier } }  // replayed on connect — de-dupe by id
{ task_id, type: 'paused' | 'message', status, ... }      // paused or resumed; a message sent to the running task
{ task_id, type: 'approval_resolved', status, approval: { id, decision } }  // approve|deny|always|expired
```

## Backend process (`src/main/backend.ts`)
Resolution on startup (and on `backend:restart`):
1. `STEADESK_BACKEND_URL` set → **external** mode: nothing spawned; token = `STEADESK_TOKEN` env or `$STEADESK_HOME|~/.steadesk/api_token` (re-read every call).
2. Packaged (`app.isPackaged`) → spawn `<resources>/backend/steadesk-backend[.exe]` (PyInstaller one-folder build).
3. Dev → spawn `STEADESK_BACKEND_CMD` (default `uv run python server.py`; split shell-free, quotes honoured) in `STEADESK_BACKEND_DIR` (default `../computer-agent`). On Windows `shell: true` is used only when the command resolves to a `.cmd`/`.bat` shim.
4. Spawn fails (ENOENT, missing dir…) → external mode at `http://127.0.0.1:8000` + token file; the reason is logged.

Managed mode picks a free port (bind :0), generates a token (`randomBytes(32).toString('base64url')`, never written to disk) and passes `STEADESK_PORT` / `STEADESK_TOKEN` (+ inherited env, `PYTHONUNBUFFERED=1`). Main polls `GET /api/health` with the bearer token every 300ms (90s timeout): status `starting` → `ready` | `failed` (error + log path; early exit reports the exit code and last output lines). External mode also accepts a 404 from `/api/health` (older backends).
- Child stdout/stderr → `app.getPath('logs')/backend.log` (truncated each launch; dev: `~/Library/Logs/steadesk/backend.log` on mac).
- Quit: `before-quit` holds the quit until the child exits — POSIX: spawned `detached` and killed by process group (`kill(-pid, SIGTERM)`, SIGKILL after 3s); Windows: `taskkill /PID <pid> /T /F`. `will-quit`, process `exit` and SIGINT/SIGTERM/SIGHUP also kill synchronously. A hard crash of Electron (SIGKILL) can still orphan the backend.
- macOS attributes permissions to the responsible app: the spawned backend's Accessibility/Screen Recording grants belong to Steadesk.app (in dev: the Electron binary).

## Auth + approvals
- Every backend call goes through `authFetch` in `api/index.ts` (`Authorization: Bearer <token>`) against the `baseUrl` from `windowAPI.getBackendInfo()`; WS uses `wsUrl` + `?token=`. The live `/api/screenshot` is fetched with `authFetch` (Bearer) as a blob; only `<img>` frame URLs (`frameUrl()`) put the token in `?token=`. Info is cached and updated by `backend:status` pushes; `authFetch`/`watchTask` wait while the backend is `starting`. On 401 / WS close 4401 the info is re-read once and retried; then `AUTH_ERROR_MESSAGE` is shown.
- UI: while not `ready`, `BackendStatusCard` replaces the composer ("Starting Steadesk…", or the error + log path + Try again). App reloads models + sessions each time status becomes `ready`.
- CSP (`index.html`) allows `http://127.0.0.1:*` / `ws://127.0.0.1:*` (any port) in `connect-src` / `img-src`, and `blob:` in `img-src` (Live view object URLs).
- Approval cards are live-only state on the live turn, positioned by `stepIndex`; they collapse to one line once answered. Buttons are disabled for 600 ms after appearing. ⌘/Ctrl+Enter approves, except while a message is being typed.
- `TaskOptions` modes: ask, plan (`plan_first`), auto (`trust_mode`). Auto lasts one task, and deleting, sending, paying and secrets still ask.

`StartTaskRequest` includes optional `session_id` to append to an existing session (multi-turn).

## Chats and the running task (`useSession`)
- One task runs at a time (there is one mouse). `live` is that task's turn; `view` is the chat on screen. `current` is `live` when it belongs to `view`. Leaving a running chat keeps its WebSocket, so steps and approvals are there on return.
- While a task runs elsewhere, sending is blocked and a notice links to it. A quick-entry query that can't start becomes the draft; otherwise it starts a new chat.
- When a follow-up starts, the finished live turn moves into `view.turns`. Opening a finished chat rebuilds turns from its transcript; a turn without result or error shows as "This task has no result".
- Text deltas accumulate in `live.streaming` and clear when their step arrives.
- The backend error `stopped` means the user pressed Stop and is shown neutrally; "Stopped: this task reached its…" is the budget notice.

## Saved tasks
- The app starts due tasks while it is open, after a 20 s countdown, never in trust mode. More than 10 minutes late counts as missed.

## Usage, live view, replay
- Budget (`steadesk-budget`) is sent as `budget_usd` only when set. `UsageMeter` replaces the task options while a task runs; `TurnFooter` shows the summary (click for the breakdown), Copy answer and Replay. "~" = estimated, "cost n/a" = unknown price, "+" on a chat = some usage unpriced.
- `LiveView` (open state in `steadesk-live-view-open`) polls `/api/screenshot` one request at a time with a 1.5 s gap, pauses while the window is hidden, and revokes replaced URLs.
- `ReplayViewer`: ←/→, Space, Esc. A step without a frame shows the latest earlier one with a label.

## Key types
```ts
interface Turn { query: string; steps: AgentStep[]; result?: string; error?: string; usage?: TaskUsage | null; approvals?: ApprovalItem[] }
interface SessionMeta { id: string; title: string; created_at: string; updated_at: string; status: string; model?: string; preview?: string; usage?: SessionUsage | null }
interface AgentStep { id: string; stepNumber: number; thought?: string; action?: AgentAction; observation?: string; isError?: boolean; frame?: string | null }
interface TaskUsage { model?; llm_calls; input_tokens; output_tokens; cache_read_tokens; cache_write_tokens; total_tokens; cache_hit_rate?: number | null; cost_usd: number | null; cost_estimated?; budget_usd?: number | null }
```

## Window
- `data-theme` and `data-platform` are set in `index.html` before first paint. `window:set-theme` passes the mode and what it resolves to; main sets `nativeTheme.themeSource`.
- macOS: hidden title bar with native traffic lights at {16,15}, `vibrancy: 'sidebar'` behind the translucent sidebar, opaque content. Closing hides the window so the task keeps running; quitting stops it.
- Windows: frameless, `WindowControls`, acrylic in dark mode.
- `.drag` marks drag regions; buttons and inputs inside are excluded automatically.
- Links open in the browser only for http(s) and mailto. Remote images in answers are shown as links.

## API keys
- With no key, `fetchModels` throws `NoModelsError` and `KeySetup` takes the composer's place. Settings has the same form per provider. After a change call `loadModels()`.
- The key field has no "show" button on purpose: the agent takes screenshots. The key is never stored in the renderer or returned by the backend.
- `verified: false` means saved but not checked (offline, or a restricted key); the user is told.

## macOS permissions onboarding
- `PermissionsOnboarding` (macOS only, never on Windows): once the backend is `ready` it calls `GET /api/system/permissions`; if anything is missing, a panel sits above the composer with **Turn on…** for each missing one (POST `/request`, then opens its settings URL) and **Continue anyway** (dismissed for this launch). Polls every 3s while visible; when all are granted it says so and hides after 2.5s.
- Settings URLs open via `system:open-settings` IPC → `shell.openExternal` only for `x-apple.systempreferences:` URLs.

## IPC (preload → main)
```ts
window.windowAPI.minimize()
window.windowAPI.maximize()
window.windowAPI.close()
window.windowAPI.isMaximized() → Promise<boolean>
window.windowAPI.setTheme(mode, resolved)
window.windowAPI.focusWindow() / requestAttention()   // notifications
window.windowAPI.onMenuCommand(cb) → unsubscribe fn       // new-task | search | settings | toggle-sidebar | connectors | stop | pause
window.windowAPI.onSpotlightQuery(cb) → unsubscribe fn
window.windowAPI.userName            // OS username, for the greeting
window.windowAPI.platform            // process.platform ('darwin' | 'win32' | …)
window.windowAPI.getBackendInfo() → Promise<{ baseUrl, wsUrl, token, status: 'starting'|'ready'|'failed', mode: 'managed'|'external', error?, logPath? }>
window.windowAPI.restartBackend() → Promise<BackendInfo>  // IPC backend:restart (Retry)
window.windowAPI.onBackendStatus(cb) → unsubscribe fn       // main pushes 'backend:status' on every change
window.windowAPI.setTaskState(state)  // drives the control bar
window.windowAPI.pathForFile(file)    // '' for pasted data
window.windowAPI.updates              // get | check | install | onChange
window.windowAPI.openSystemSettings(url) → Promise<boolean> // IPC system:open-settings; x-apple.systempreferences: only
```

## Dev commands
```bash
npm run dev            # electron-vite dev server + Electron (spawns the backend: uv run python server.py in ../computer-agent)
npm run build          # typecheck + full prod build
npm run typecheck      # TS check only (no emit)
npm run lint           # eslint (flat config in eslint.config.mjs)
npm test               # vitest run: unit tests (src/**/*.test.ts), plain Node, ~1s
npm run test:e2e       # Electron smoke test; needs `npm run build` first (runs the built out/)
npm run demo:record    # macOS: README GIF/screenshots from ../computer-agent/demo (scripted model, no key)
python scripts/make-icon.py  # app icons in resources/
npm run format         # prettier --write . (not enforced by lint; see below)
npm run build:backend  # scripts/build-backend.mjs → uv run pyinstaller steadesk-backend.spec --noconfirm in ../computer-agent
npm run dist:mac       # build:backend + build + electron-builder --mac --<host arch> (DMG)
npm run dist:win       # build:backend + build + electron-builder --win --x64 (NSIS)
```
Env knobs: `STEADESK_BACKEND_URL` (use an already-running backend), `STEADESK_BACKEND_CMD`, `STEADESK_BACKEND_DIR`, `STEADESK_TOKEN` / `STEADESK_HOME` (external mode token).

## Lint, tests + CI
- **Lint** (`eslint.config.mjs`): `@electron-toolkit` TS + React + react-hooks + react-refresh rules. `explicit-function-return-type` is off for the renderer (components/hooks return JSX / big inferred objects; `tsc` already checks them) and for plain JS; main + preload keep it (IPC surface). `prettier/prettier` is off in lint: much of the code predates the Prettier config, so formatting is a separate `npm run format` pass. Keep new files Prettier-clean (`npx prettier --check <files>`).
- `react-refresh/only-export-components`: a `.tsx` file exports only components; put hooks/helpers in `hooks/` or `utils/` (e.g. `useTheme`, `isBudgetStop`).
- **Unit tests** (Vitest, `vitest.config.ts`): pure helpers only (`utils/usage.ts`, `actionLabels`, `greeting`, the API client with stubbed `window.windowAPI` + `fetch`, `buildTaskPayload`, `splitCommand`). No DOM / React testing library; the API module reads `window` at import, so tests stub it and `vi.resetModules()` per test.
- **E2E** (`e2e/smoke.mjs`): launches Electron on `out/` with a temp `STEADESK_HOME` and `--user-data-dir` (your localStorage/settings are untouched); the app spawns `e2e/mock-backend.mjs` itself. Flow: ready → add an API key (refused, then accepted) → send task → approval card → leave the chat and come back → Approve → result + cost → Replay → step details → dark theme → remove the key. ~3–5s. On failure: `test-results/e2e-failure.png`, exit 1. The app quits normally (stopping the mock); any leftover Electron/mock pid is killed. Note: the mock's output still goes to the dev `backend.log` (`app.getPath('logs')`).
- **CI** (`.github/workflows/ci.yml`): `macos-latest` + `windows-latest`, Node from `.nvmrc` (22), npm cache; `npm ci` → lint → typecheck → `npm test` → build → `test:e2e`; uploads `test-results/` on failure.

## Packaging (`electron-builder.yml`)
- `extraResources`: `../computer-agent/dist/steadesk-backend` → `backend` in the app's resources. **Run `npm run build:backend` first** (the `dist:*` scripts do): if the folder is missing electron-builder only warns ("file source doesn't exist") and the packaged app falls back to an external backend at :8000.
- mac: `dmg` + `zip` (what updates download) for the host arch, passed by `dist.mjs`. Don't list an `arch` in the config: it is built as well, with the wrong backend inside.
- Updates: `STEADESK_UPDATE_URL` when packaging writes `app-update.yml`. Keep `publish: null`, or electron-builder uses the git remote as the feed. `--mac dir` never writes the file, so test with `zip`. win: `nsis` x64.

## Connectors page
- Lists only what `GET /api/connectors/` returns; `utils/connectorMeta.ts` adds logos and descriptions. The search box appears from 9 connectors.
- `token` connectors show a paste form; the others open `auth_url` in the browser and poll until connected or failed (5 min limit, stops on unmount). `missing` settings are explained in `../computer-agent/docs/connectors.md`. Disconnect asks first.

## Keyboard
- Application menu: ⌘/Ctrl + N new task, K search, B sidebar, . stop, comma settings, Shift+C connectors. Global: ⌘/Ctrl+Shift+Space quick entry; ⌘/Ctrl+Shift+. stop (only while a task runs).
- `Menu`: arrows, Home/End, first letter, Esc. `Dialog` uses the native `<dialog>` (focus trap, Esc, focus return).
