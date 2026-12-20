# Agents

This repository defines one primary agent: **Steadesk**.

Steadesk is a computer-use agent for Windows and macOS that can:
- observe desktop state through screenshots,
- invoke structured tools,
- execute shell commands (with safety guardrails),
- and iterate until a task is complete.

This document is for coding agents that need to understand project structure, module ownership, and where to make changes safely.

## Project Snapshot

- Name: `computer` (Steadesk runtime)
- Platform: Windows and macOS (`steadesk/platform/` picks the implementation)
- Python: `>=3.13` (managed with `uv`)
- Entry flow: `main.py` -> `steadesk.orchestrator.core.Agent`
- API entry: `server.py` -> `steadesk.api.app` (FastAPI, port 8000)


## WSL Execution Note

- When working from WSL in this repository, do not assume `uv` or `python` is available in the Linux environment.
- Use the Windows virtualenv interpreter directly: `./.venv/Scripts/python.exe`
- Prefer commands such as `./.venv/Scripts/python.exe main.py` and `./.venv/Scripts/python.exe -m pytest tests -q`
- Provider API keys come from the environment or the repo `.env` (`python -m steadesk.cli setup`).
- Runtime provider/model selection lives in `.credentials/llm_config.json`.


## Runtime Architecture

1. `main.py` reads user prompt, loads environment variables, creates LLM client, then calls `Agent.print_response`.
2. `steadesk.orchestrator.core.Agent` builds a tool registry and desktop controller, creates prompts, and runs the action loop.
3. The chosen LLM adapter (`steadesk.llms.*`) receives serialized messages + tool schemas and returns tool calls.
4. `Registry.execute()` validates tool args (Pydantic), executes tool function, and returns a `ToolResult`.
5. Desktop/tool outcomes are injected back into messages until `done_tool` is called.


## Module Responsibilities

### `steadesk/orchestrator`
- `core.py`: Main autonomous loop (LLM call, tool execution, retries, termination). Also filters screenshot tool calls from batches that contain a shell call.
- `views.py`: Core agent data models (`AgentStep`, `AgentResult` (with `steps` + `usage`), `Action`, `AgentData`).
- `usage.py`: `UsageTracker` (tokens, cache hits, dollars per task) and `BudgetExceeded`. `Agent.invoke(budget_usd=...)` stops the task when the budget is reached; `Agent(max_steps=...)` caps steps.
- `frames.py`: `FrameRecorder` saves a JPEG per screen step (tool image, or a capture after desktop/app/browser actions) to `.sessions/frames/<session>/` for replay.
- `changes.py`: `ChangeLog` per chat (`.sessions/changes/`): move, copy, make_folder, write, trash, and `undo`.
- `attachments.py`: pasted pictures go to `~/.steadesk/uploads`; dropped files keep their place.
- `registry/`: Tool registration, schema emission, execution + validation.
- `tools/`: Modular tool system (each tool has its own implementation + schema files).
  - `base.py`: `SharedBaseModel` base class for all tool schemas.
  - `files_tool.py`: the undoable `files` tool; the changes themselves are in `changes.py`.
  - `{tool}_tool.py`: Tool implementations (`desktop_tool`, `shell_tool`, `memory_tool`, `browser_tool`, `general_tool` for `done`/`app`/`scrape`).
  - `{tool}_schema.py`: Tool argument schemas (Pydantic models).
  - `service.py`: Re-exports for backward compatibility.
  - `views.py`: Re-exports for backward compatibility.
- `browser/`: Browser automation and snapshot capture via Playwright.
  - `controller.py`: Async Playwright browser control (navigation, interaction, screenshot).
  - `relay.py`: Extension relay for accessing Chrome user profiles.
  - `snapshot.py`: Browser page state capture (DOM, loaded resources, page metrics).
  - `config.py`: Browser configuration (profiles, launch args, timeouts).
  - `constants.py`: Browser-related constants.
  - `state.py`: Browser state dataclass.
- `shellmiddleware/command_safety.py`: Pattern lists: `BLOCKED` (never runs) and `CONFIRM` (always flagged). The full risk decision lives in `steadesk/safety/policy.py`.
- `shellmiddleware/search_rules.py`: File-search validation and consecutive-failure tracking. Blocks extension-only searches, bad search patterns (GCI -Recurse, where.exe wildcards), and stops the agent after 2 consecutive empty results.
- `desktop/controller.py`: compatibility shim; desktop control lives in `steadesk/platform/`.
- `desktop/state.py`: App and desktop state dataclasses/enums.
- `tree/inspector.py`: Accessibility tree traversal. **Used only by `scrape_tool`** for browser DOM content extraction — not used for general desktop perception.
- `tree/state.py`: Node/state models for interactive/scroll/text elements.
- `watchdog/observer.py`: UIA event thread (focus, structure, property change listeners).
- `prompts/`: Prompt templates + generator for system and observation messages.
- `context/`: Context window management package.
  - `constants.py`: Toggleable settings (block removal, screenshot removal, cache breakpoints).
  - `manager.py`: `ContextManager` — block trimming, screenshot expiry, sticky cache marking.

### `steadesk/api` — FastAPI backend for frontend integration
- `auth.py`: `TokenAuthMiddleware`: every `/api` request and WebSocket needs the per-launch token (`Authorization: Bearer` or `?token=`), written to `~/.steadesk/api_token` (or `STEADESK_TOKEN`). Foreign browser origins get 403.
- `app.py`: FastAPI app with token auth + CORS restricted to the app origins, lifespan (startup/shutdown for MCP plugin system), mounts all routers. Creates singleton `MCPManager` shared by connectors + tasks routers.
- `routers/tasks.py`: REST + WebSocket endpoints.
  - `POST /api/tasks` — start a new agent task (runs `Agent.invoke` in a thread pool). Passes `mcp_manager` to Agent.
  - `DELETE /api/tasks/{task_id}` — stop a running task (pending approvals are denied).
  - `POST /api/tasks/{task_id}/approvals/{approval_id}` — answer an approval request (`approve` / `deny` / `always`).
  - `WS /api/ws/{task_id}` — stream step updates to frontend as JSON frames (`TaskUpdateFrame`). Replays steps already taken, and the final frame if the task has finished.
- `routers/models.py`: `GET /api/models` for the model picker.
- `routers/keys.py`: provider API keys for the app (status, check + save, remove). Never returns or logs a key.
- `routers/screenshot.py`: `GET /api/screenshot` — returns a live JPEG screenshot of the desktop.
- `routers/sessions.py`: Session CRUD, search, activity, file changes + undo.
- `routers/attachments.py`, `routers/saved_tasks.py`, `routers/settings.py`: see the API table.
- `routers/connectors.py`: MCP connector management. Browser sign-in runs in the background; poll the list for `connected` or `error`.
  - `GET /api/connectors` — list all connectors with connection status.
  - `POST /api/connectors/{id}/connect` — connect with a token, or return `auth_url`.
  - `DELETE /api/connectors/{id}` — disconnect + remove credentials.
  - `GET /api/connectors/{id}/tools` — list tools from connected MCP server.
- `models.py`: Pydantic request/response models (`StartTaskRequest`, `StartTaskResponse`, `AgentStepModel`, `TaskUpdateFrame`).
- `state.py`: In-memory task store (task status, steps, queues for WS broadcast).
- `routers/system.py`: `GET /api/health`, `GET /api/system/permissions`, `POST /api/system/permissions/{id}/request`.
- `server.py` (project root): `uvicorn` entry point on 127.0.0.1, port `STEADESK_PORT` (default 8000). The desktop app normally starts it itself with `STEADESK_PORT` + `STEADESK_TOKEN`.

### `steadesk/platform` — one desktop API, an implementation per OS
- `__init__.py`: `get_desktop()` returns `WindowsDesktop` or `MacDesktop`; `BaseDesktop` is the type to annotate with.
- `base.py`: shared logic. Screenshots are downscaled with the aspect ratio kept (`render_size()`, max 1280x800); the model answers in that space and `upscale_loc()` maps to logical screen coordinates (handles Retina). Mouse/keyboard via pyautogui, OS-aware shortcut names, the `app` tool dispatcher (resize coordinates are converted too).
- `windows.py`: UIA + win32 for apps/windows, PowerShell shell, UIA wheel scrolling, DPI awareness. The only module allowed to import Windows packages.
- `macos.py`: AppKit/Quartz (pyobjc) for running apps and display info, `open -a` / `osascript` for launching, switching and window placement, `zsh -l -c` shell, `pbcopy`/`pbpaste`. `ctrl+<letter>` editing shortcuts become `cmd+<letter>`.
- `permissions.py`: macOS Accessibility / Screen Recording status and prompts (ctypes; empty on Windows). Served by `GET /api/system/permissions`.

### `steadesk/orchestrator/excel` — Excel backends (strategy pattern)
- `get_excel_backend()` picks the backend from `STEADESK_EXCEL_BACKEND` (`auto` = openpyxl everywhere; `xlwings` = live Excel window, Windows only, falls back to openpyxl).
- `openpyxl_backend.py`: default, file-based, no Excel needed. No calculation engine (formula reads return the formula + Excel's cached value), no PivotTables/screenshots — those raise `ExcelUnsupportedError` with a workaround. **Data-loss guard:** refuses to save over an existing file containing charts, images, pivots, macros etc. (openpyxl would drop them) and asks for `save_as`.
- `xlwings_backend.py`: the former experimental COM controller; never quits or silently saves an Excel the user already had open.
- `describe_file_change(args)`: used by the safety policy so saving/creating/overwriting a workbook needs approval.

### `steadesk/safety` — guardrails (see SECURITY.md)
- `policy.py`: `classify(tool, args) -> Verdict(tier, reason, key, summary)`. Tiers: `read` (auto), `write` (needs approval), `blocked` (never). Shell commands use an allowlist over every pipeline stage / segment / subexpression; unknown commands are `write`. `classify_connector`: only clearly reading MCP tool names are `read`, unknown ones ask. `classify_files`: every `files` change asks. `Verdict.sensitive` asks even in trust mode; `Verdict.changes` feeds the approval card.
- `gui.py`: risk of clicks, typing and browser actions, from the control's label and the model's description; off-limits apps, folders and sites; Steadesk's own window (`STEADESK_APP_PID`).
- `control.py`: pause, resume, stop and mid-task messages. The loop checks between actions.
- `approvals.py`: `ApprovalGate` (applied in `Agent.invoke` before every non-`done` tool), `ApprovalRequest`, `terminal_approver` for the CLI. Trust mode auto-approves `write` unless `sensitive`, for one task; `session_allow` holds "always allow in this chat" keys.
- `paths.py`: `resolve_inside(base, rel)` and `safe_id()`; used by the memory tool and session store.
- `files.py`: `write_private()` (0600 files, 0700 dirs) `steadesk_home()` (`~/.steadesk`, or `$STEADESK_HOME`) and `data_root()`: where `.env`, `.credentials`, `.sessions`, `.memories` and `LOGS` live (the repo, or `~/.steadesk` in the installed app). Never store data relative to `__file__`.

### `steadesk/settings.py`, `steadesk/sessions`
- `settings.py`: `~/.steadesk/settings.json`: off-limits lists, pause on mouse, replay days.
- `sessions/store.py`: transcripts, search, activity. `sessions/saved.py`: saved tasks and when they are due; the app starts them, never in trust mode.

### `steadesk/llms`
- Common contract:
  - `base.py`: `BaseChatLLM` protocol.
  - `views.py`: `ChatLLMResponse`, usage model, tool call model.
  - `pricing.py`: per-model $/MTok (`PRICES`), `request_cost(model, usage)`. Update when provider prices change; unknown models report tokens but no dollars.
  - `factory.py`: `build_runtime_llm(model_override=None)` — picks provider/model (override > `.credentials/llm_config.json` > catalog default), resolves the API key, instantiates the adapter. A model ID from another provider's catalog switches provider.
- Provider adapters (both stream every request through the official SDK):
  - `anthropic.py` — `ChatAnthropic`, Messages API via `client.beta.messages.stream`. Adaptive thinking with `output_config.effort`; thinking blocks are kept in `ChatLLMResponse.provider_content` and replayed unchanged (tool_use blocks whose results were trimmed are filtered out). `thinking.block_binding.prefix_mismatch_behavior = "drop_block"` keeps context trimming from failing requests. Server-side refusal fallbacks are on for Opus/Sonnet (`enable_fallbacks`). Prompt caching on system + tools + last user message; cache read/write tokens are reported in usage. No `temperature`/`budget_tokens` (rejected by current models).
  - `openai.py` — `ChatOpenAI`, Responses API (`store=False`, `include=["reasoning.encrypted_content"]`, per-session `prompt_cache_key`). Reasoning items are replayed before their function calls.
  - Other providers' adapters (Google, Groq, Mistral, Ollama, Azure, OpenRouter, Cerebras) were removed because nothing used them; write a new one and wire it into `factory.py` + `auth/catalog.py`.

### `steadesk/messages`
- Unified internal message types used across providers:
  - `SystemMessage`, `HumanMessage`, `AIMessage`,
  - `ImageMessage`,
  - `ToolCallMessage`, `ToolResultMessage`.

### `steadesk/logs`
- `logger.py`: Async session markdown logging into `LOGS/sessions/`.
- `setup.py`: `configure_logging()` for entry points (`server.py` INFO, `main.py` WARNING; `STEADESK_LOG_LEVEL` overrides). Modules use `logging.getLogger(__name__)`: **no `print()` for diagnostics**; `print` is only for terminal UI (approval prompts, the evals CLI, `steadesk.cli`).
- `contextwindow.py`: Context window tracking helpers.

### `steadesk/tool`
- Tool decorator and schema preprocessing.
- Converts Pydantic models into provider-agnostic JSON schema consumed by registry and LLM adapters.

### `steadesk/plugins` — MCP connector system
- `catalog.py`: `CATALOG` of `ConnectorDef`s. `auth_type`: `token` (pasted), `sign_in` (browser, dynamic registration), `google` (browser, the user's own client ID), `local` (a program the user installed). Prefer the service's own hosted server. User guide: `docs/connectors.md`.
- `credentials.py`: Encrypted credential storage. Master key in the OS keyring (Windows Credential Manager / macOS Keychain via `keyring`), created only when the first credential is saved, credentials encrypted with Fernet (AES-128-CBC + HMAC) to `.credentials/connectors.enc`. Never stores credentials in plaintext on disk.
- `oauth.py`: browser sign-in through a temporary 127.0.0.1 callback server (state + PKCE), and `BearerAuth`, which refreshes tokens.
- `manager.py`: `MCPManager`. One owner task per connection (the MCP SDK must close a connection in the task that opened it); hosted servers over HTTP, local ones over stdio without secrets in their environment. Tool names prefixed with `{connector_id}__` to avoid collisions.

### `steadesk/telemetry`
- Optional PostHog integration.
- Controlled by `ANONYMIZED_TELEMETRY` env setting.

### `steadesk/uia`
- Local vendored/forked UI Automation layer used by desktop and tree modules.
- Provides controls, patterns, enums, events, and Win32/UIA helpers.

### `evals` — evaluation harness (see evals/README.md)
- `tasks/*.yaml`: 29 tasks (`setup`, `prompt` with `{workdir}`, `checks`). `spec.py` validates them; `setup_steps.py` / `checks.py` hold the step and check types.
- `runner.py`: `run_once()` = temp folder → setup → real `Agent` (write actions auto-approved and recorded, `max_steps`, timeout, budget) → checks.
- `run.py`: CLI `python -m evals.run`; `report.py`: summary table, `results/history.csv`, README block between `<!-- evals:start -->` markers.
- Adding a task requires a reference solution in `tests/test_evals.py` (fairness test).

### CI (`../.github/workflows/ci.yml`)
- On push to main and PRs: macOS + Windows, `uv sync --locked`, ruff, pytest, eval task loading. On main/manual: PyInstaller bundle + a health-check smoke test of the bundled server, uploaded as an artifact. `uv.lock` is meant to be committed.

### `tests`
- `conftest.py`: points `STEADESK_HOME` at a temp folder so tests never touch `~/.steadesk`.
- `test_evals.py`: every eval task is fair (checks fail before, pass after a reference solution); `run_once` through the real agent loop with a scripted model; pricing, usage, reports.
- `test_replay.py`: step frames (saving, downscaling, path validation, endpoint) and session usage totals.
- `test_approval_flow.py`: end-to-end approval flow through the real tasks router (WebSocket frames, approve/deny/always, trust mode, stop) with a stand-in agent.
- `test_excel_openpyxl.py`: openpyxl backend + excel tool end to end on temp files, data-loss guard, backend selection. `test_excel_xlwings_live.py`: opt-in live Excel smoke test (Windows, `STEADESK_EXCEL_LIVE_TESTS=1`).
- `test_platform.py`: screenshot scaling / coordinate mapping, macOS shortcut mapping, permissions, system endpoints, no Windows imports on other OSes.
- `test_agent_loop.py`, `test_saved_and_activity.py`: plan, attachments, messages, file changes; saved tasks, search, activity.
- `test_connectors.py`: sign-in, refresh and revocation against a local fake MCP server.
- `test_keys.py`: key endpoints, the provider check (faked network), secrets kept from shell commands, data location.
- `test_safety.py`: risk tiers (including known bypass attempts), approval gate, path confinement, API auth middleware, SSRF checks.
- `test_llm_layer.py`: pytest unit tests for API keys, the factory, both LLM adapters (request shape and response parsing with fake clients), context pinning and session history. Runs on any OS: `python -m pytest tests -q`.
- `test_core.py`: context trimming (turn limit, screenshot expiry with its tool call), every tool's schema and both providers' formatting, registry argument handling, session storage.


## Tooling Surface (Agent-Visible)

Registered in `Agent.registry` (built-in tools):
- `desktop`: unified desktop actions (`click`, `type`, `scroll`, `drag`, `move`, `shortcut`, `hold_key`, `wait`, `multi_select`, `multi_edit`, `screenshot`) via pyautogui
- `browser`: browser automation via Playwright (navigate, click, type, screenshot)
- `app`: app launch/switch/resize
- `shell`: PowerShell execution (guarded by `CommandGuard` + `SearchValidator`)
- `memory`: persistent markdown memory files in `<repo>/.memories` (paths confined)
- `web_search`, `web_fetch`: web lookup
- `files`: move, copy, trash, make folder, write text; undoable
- `excel`: Excel workbooks (file-based by default; live Excel on Windows with `STEADESK_EXCEL_BACKEND=xlwings`)
- `done`: terminal tool to finalize answer

**MCP connector tools** (dynamic, from connected MCP servers):
- When connectors are connected via the Connectors page, their MCP tools are merged into the agent's tool schema at task start.
- MCP tool names are prefixed: `{connector_id}__{tool_name}` (e.g. `github__list_repos`).
- In the agent loop (`core.py`), tool calls with `__` in the name are routed to `MCPManager.call_tool()` instead of the built-in registry.


## Abandoned / Dormant Concepts

These modules exist in the codebase but are **not active** in the current agent perception pipeline:

- **`desktop.get_state(use_vision=False)`** — previously used to generate text-based desktop observations from the UI accessibility tree. Abandoned; the agent now observes exclusively via screenshots.
- **`Prompt.screenshot_observation()`** — observation text generated from desktop state. Commented out in `service.py` screenshot case; not called anywhere active.
- **`use_vision` flag on `Agent`** — the parameter still exists but has no effect; vision is always screenshot-based.
- **Inspect mode** — was removed; there is no non-screenshot observation mode.
- **`tree/inspector.py` for desktop perception** — the UI tree is still traversed, but **only** to serve `scrape_tool` (browser DOM extraction). It is not used to describe general desktop state to the agent.
- **`tools/guard.py`** — deleted; replaced by `shellmiddleware/command_safety.py`.


## Configuration and Environment

- Provider API keys are in the system keychain. `.env` (in `data_root()`) still works for them and holds connector settings (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `SPOTIFY_MCP_DIR`). Shell environment variables take precedence over `.env`.
- `.credentials/llm_config.json` — active provider + model selection (`provider`, `model`, `reasoning_level`). Managed by `python -m steadesk.cli`.
- `.credentials/connectors.enc` — encrypted connector credentials (Fernet). Master key stored in OS keyring. **Never committed** (in `.gitignore`).

**Auth modules** (`steadesk/auth/`):
- `api_keys.py` — `resolve_api_key()` (env, keychain, then `.env`), `save_api_key()` (keychain; `.env` only if there is none), `clear_api_key()`.
- `llm_config.py` — loads/saves `.credentials/llm_config.json`.
- `catalog.py` — frozen dataclasses: each provider's key env vars, models, and reasoning levels.
- Core dependencies in `pyproject.toml` include:
  - desktop automation (`pyautogui`; Windows: `pywin32`, `comtypes` + the vendored `steadesk/uia`; macOS: pyobjc),
  - LLM SDKs (`anthropic`, `openai`),
  - API server (`fastapi`, `uvicorn`),
  - MCP connector system (`mcp`, `cryptography`, `keyring`, `httpx`),
  - infra (`pydantic`, `rapidfuzz`, `markdownify`, `posthog`).


## Common Dev Commands

```bash
uv sync
uv run python main.py          # CLI agent
python server.py               # API server on :8000 (or STEADESK_PORT)
uv run pyinstaller steadesk-backend.spec --noconfirm   # bundle the backend for the desktop app
uv run python -m pytest tests -q
uv run python -m evals.run --list                     # eval tasks; real runs cost API credits
uv run ruff check .                                   # lint (config in pyproject.toml; steadesk/uia excluded)
STEADESK_LOG_LEVEL=DEBUG python server.py               # log every model call and tool result
tree /f /a
```


## Where To Change Code

- **Add or modify a tool:**
  - schema: `steadesk/orchestrator/tools/{tool}_schema.py`
  - implementation: `steadesk/orchestrator/tools/{tool}_tool.py`
  - registration: `steadesk/orchestrator/core.py` (tool list in `Registry([...])`)
  - backward compatibility: optionally update `service.py` and `views.py` re-exports

- **Add/modify shell safety rules:**
  - destructive command blocking/confirmation: `steadesk/orchestrator/shellmiddleware/command_safety.py`
  - search pattern enforcement + failure tracking: `steadesk/orchestrator/shellmiddleware/search_rules.py`

- **Add/modify provider support:**
  - new adapter in `steadesk/llms/`
  - ensure `invoke()` returns `ChatLLMResponse`
  - implement message serializer + tool schema formatter
  - register in `steadesk/llms/factory.py` (`build_runtime_llm`)
  - add provider entry to `steadesk/auth/catalog.py`

- **Change prompt behavior:**
  - templates in `steadesk/orchestrator/prompts/*.md`
  - assembly logic in `steadesk/orchestrator/prompts/generator.py`

- **Change desktop action behavior:**
  - shared: `steadesk/platform/base.py`; per OS: `steadesk/platform/windows.py`, `steadesk/platform/macos.py`

- **Change browser automation behavior:**
  - Playwright control: `steadesk/orchestrator/browser/controller.py`
  - Browser snapshots: `steadesk/orchestrator/browser/snapshot.py`
  - Profile management: `steadesk/orchestrator/browser/relay.py` + `config.py`

- **Change browser scraping behavior:**
  - `steadesk/orchestrator/tree/inspector.py`

- **Add API endpoints for the frontend:**
  - add router in `steadesk/api/routers/`
  - register in `steadesk/api/app.py`
  - add models in `steadesk/api/models.py`

- **Add a new MCP connector:**
  - Add a `ConnectorDef` to `CATALOG` in `steadesk/plugins/catalog.py`; it appears in `GET /api/connectors`
  - Logo and description: `src/renderer/src/utils/connectorMeta.ts` in `app/`. Setup steps: `docs/connectors.md`


## API Contract (for frontend)

Base URL: `http://127.0.0.1:8000`. Every request needs `Authorization: Bearer <token>` (WebSocket and image URLs: `?token=`); the token is in `~/.steadesk/api_token`.

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/health` | `{status, version, platform}`. |
| `GET` | `/api/system/permissions` | macOS permission status (`[]` on Windows). |
| `GET` | `/api/models` | Models for providers that have a key: `{provider, default, models:[{id,label,provider}]}`. |
| `GET` | `/api/keys` | `{providers:[{id, label, key_url, configured, ending, from_environment}]}`. |
| `POST` | `/api/keys/{provider}` | Body `{api_key}`. Checks the key with the provider, then saves it: `{provider, verified}`. 400 if refused, 409 if set in the environment. |
| `DELETE` | `/api/keys/{provider}` | Remove a saved key (204, or 409). |
| `POST` | `/api/tasks` | Start agent task. Body: `{query, model?, session_id?, trust_mode?, plan_first?, attachments?, budget_usd?}`. With `session_id`, the last 10 question/answer pairs of that session are given to the agent as history. Returns `{task_id, session_id}`. |
| `DELETE` | `/api/tasks/{task_id}` | Stop a running task. |
| `POST` | `/api/tasks/{task_id}/approvals/{approval_id}` | Body `{decision: approve\|deny\|always, text?}`; `text` is the edited plan. 204, or 409 if already resolved. |
| `WS` | `/api/ws/{task_id}` | Stream step updates. Each frame is a `TaskUpdateFrame` JSON object. |
| `GET` | `/api/screenshot` | Live desktop screenshot as JPEG; `?width=960&quality=70` for the live view. 503 if capture fails. |
| `GET` | `/api/sessions` | List all sessions. |
| `GET` | `/api/sessions/{id}` | Get session metadata + transcript. |
| `DELETE` | `/api/sessions/{id}` | Delete session (and its frames). |
| `GET` | `/api/sessions/{id}/frames/{name}` | A step's saved screen (JPEG) for replay. |
| `POST` | `/api/tasks/{task_id}/pause`, `/resume` | Hold or continue before the next action. |
| `POST` | `/api/tasks/{task_id}/messages` | Body `{text}`. Read before the next step; 409 once the task is ending. |
| `POST` | `/api/attachments` | Save a pasted picture. |
| `GET` | `/api/search?q=`, `/api/activity` | Search inside chats; everything tasks did. |
| `GET` / `POST` | `/api/sessions/{id}/changes`, `/changes/undo` | A chat's file changes; put them back. |
| | `/api/saved-tasks` | Saved tasks: GET, POST, PATCH, DELETE, and `POST /{id}/settle` after a due one ran or was missed. |
| `GET` / `PATCH` | `/api/settings` | Off-limits lists, pause on mouse, replay days. |
| `GET` | `/api/connectors` | List all connectors with connection status + tools. |
| `POST` | `/api/connectors/{id}/connect` | Connect (token in `api_key`, or returns `auth_url`). 409 if settings are missing. |
| `DELETE` | `/api/connectors/{id}` | Disconnect + remove credentials. |
| `GET` | `/api/connectors/{id}/tools` | List tools from connected MCP server. |

`TaskUpdateFrame` shape:
```json
{
  "task_id": "...",
  "type": "delta | step | usage | done | error | approval_request | approval_resolved | paused | message",
  "status": "running | done | failed",
  "delta": "...",
  "step": {
    "id": "...",
    "stepNumber": 1,
    "action": { "name": "shell", "params": {} },
    "observation": "...",
    "isError": false,
    "frame": "<task_id>-001.jpg | null"
  },
  "result": "...",
  "error": "...",
  "approval": { "id": "...", "tool": "shell", "summary": "...", "args": {}, "reason": "...", "tier": "write" },
  "usage": { "model": "...", "llm_calls": 3, "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0,
             "cache_write_tokens": 0, "total_tokens": 0, "cache_hit_rate": 0.9, "cost_usd": 0.042,
             "cost_estimated": false, "budget_usd": 0.5 }
}
```


## Safety Notes

- This agent operates with the same OS privileges as the running user.
- Every tool call passes `steadesk.safety.policy` + `ApprovalGate`: changes need the user's approval (in-app card or CLI prompt), catastrophic commands never run. `SearchValidator` still enforces search patterns. This is not a sandbox — see SECURITY.md.
- Desktop actions and shell commands can affect local files/apps; validate changes during development.
