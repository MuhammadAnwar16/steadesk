# Security

## Reporting a vulnerability

**Please don't open a public issue.** Report it privately through [GitHub's private vulnerability reporting](https://github.com/MuhammadAnwar16/steadesk/security/advisories/new). Include the version or commit, your operating system, the steps to reproduce it and what an attacker could do with it. Leave out real keys and personal files.

This is a small project, so replies are best effort. You will be credited in the advisory unless you prefer not to be. Fixes go to `main`; there are no older supported versions yet.

A way to make Steadesk change, send or delete something **without the approval it should have asked for** counts as a vulnerability, even if it needs a hostile web page or file. The [known limits](#out-of-scope--known-limits) below don't.

## About this document

Steadesk is an agent that can run shell commands, click and type on your desktop, drive your browser and act on connected accounts. This document states what it defends against, how, and what it does not try to solve.

## Threat model

| Threat | Example | Defence |
|---|---|---|
| **A web page attacks the local API** | A site you visit sends `POST http://127.0.0.1:8000/api/tasks` to run a command, or loads `/api/screenshot` | Per-launch API token (below); browser origins other than the app's are refused |
| **A web page poses as the browser extension** | A site opens `ws://127.0.0.1:18792/extension` and drives your logged-in tabs | `chrome-extension://` origin required, plus a pairing token |
| **The model does something harmful** (a mistake, or instructions planted in a web page, email or file it read) | `Remove-Item -Recurse`, installing software, sending an email | Risk tiers: anything that changes the system asks you first; a short list of catastrophic commands never runs |
| **The model escapes its storage folders** | memory tool writes `../../.ssh/authorized_keys`; a crafted session id reads another file | Paths resolved and confined to their base folder |
| **The model reaches internal services through web fetch (SSRF)** | Fetching `http://169.254.169.254/` or a public URL that redirects to `http://10.0.0.1/admin` | Every hop's host and resolved IPs are checked; private, loopback, link-local, mapped and reserved addresses refused; downloads capped |
| **A connector acts on your account without asking** | A connected service offers `notion-create-pages` | Only tools whose names clearly say they read run on their own; everything else asks |
| **An update installs someone else's code** | A build picks up an update address nobody chose | Updates are off unless an address is set when packaging |
| **Secrets leak from disk** | Another local user reads `.env` or `.credentials/` | Secrets written owner-only (0600, folders 0700) from creation; keys never printed |

## Defences in detail

### 1. Local API authentication (`computer-agent/steadesk/api/auth.py`)
- At startup the backend creates a random 256-bit token and writes it to `~/.steadesk/api_token` (owner-only). Set `STEADESK_TOKEN` to choose it yourself; set `STEADESK_HOME` to move the folder.
- Every `/api` request needs `Authorization: Bearer <token>`. WebSockets and image URLs, which cannot set headers, pass `?token=`. Comparison is constant-time.
- The desktop app's main process reads the token file on demand (so backend restarts are picked up) and hands it to the renderer over IPC.
- CORS allows only the app's origins (`http://localhost:5173` in development, `null` and `file://` for the packaged app, which sends the first on requests and the second on WebSockets). Requests carrying any other `Origin` are refused with 403 even if the token is right.
- A web page cannot read the token file, so it cannot authenticate. That is the real protection; the origin check is defence in depth (`null` is also the origin of sandboxed iframes, which is why the token is still required).

### 2. Risk tiers and approvals (`computer-agent/steadesk/safety/policy.py`, `computer-agent/steadesk/safety/approvals.py`)
Before every tool call the agent loop asks the policy for a tier:

| Tier | Runs | Examples |
|---|---|---|
| `read` | automatically | `Get-ChildItem`, `fd`, `rg`, `Get-Content`, `ls`, ordinary clicks and typing, `gmail__search_emails` |
| `write` | after you approve | deleting, writing or moving files, output redirection, installs, registry, network tools, starting programs, `Invoke-Expression`, .NET static calls, clicks on Send / Delete / Pay / Allow, every `files` change, `gmail__send_email` |
| `blocked` | never | shutdown/restart, disk formatting and partitioning, boot configuration, disk wiping; on macOS also `diskutil erase*`, `csrutil`, `nvram`, `fdesetup`, `rm -rf ~`, raw `dd` to disks; Steadesk's own window; apps, folders and sites you put off limits |

- Excel edits stay in memory; saving, creating or overwriting a workbook on disk asks first.
- Shell commands are judged by an **allowlist** (PowerShell rules on Windows, zsh rules on macOS, where backticks also run commands): a command runs on its own only if every part (each pipeline stage, `;`/`&&` segment, script block and `$(...)` subexpression, including inside double quotes) is a known read-only command and nothing is redirected to a file. Unknown commands ask.
- In the desktop app the request appears as a card in the chat: **Approve**, **Deny**, or **Always allow in this chat** (remembered per command name, such as `Copy-Item`, for the rest of that chat). Requests expire after 10 minutes; stopping a task denies anything pending.
- In the terminal CLI you get a `y / n / a` prompt; without an interactive terminal the action is denied.
- **"Work without asking"** lasts for one task. It skips approval for ordinary changes, but deleting, sending, paying, granting access and anything near keys or logins still ask. `blocked` actions still never run. Scheduled tasks never use it.
- **"Plan first"** shows a plan you can edit before anything happens. It is guidance for the model, not permission: each change still asks.
- **Clicks, typing and browser actions** (`computer-agent/steadesk/safety/gui.py`) are judged by the control's name, from the accessibility API or the web page, and by what the model says it is about to click. Either one sounding like sending, deleting, paying or granting access is enough to ask. Typing into a terminal is judged as a shell command.
- **Off limits** (Settings): apps, folders and websites Steadesk may not use. Password managers are on the list from the start, and blocked apps are covered in screenshots.
- **The `files` tool** moves, copies, writes and trashes files so that the changes can be undone from the chat. Deleting means the system Trash. Changes made by shell commands can't be undone this way.
- When an action is refused, the model is told not to retry it or work around it with another command.

### 3. Path confinement (`computer-agent/steadesk/safety/paths.py`)
- The memory tool resolves every path inside `<repo>/.memories`. Absolute paths, drive letters, UNC paths, `..` and symlinks that lead outside are rejected.
- Session ids, which come from API clients and become file names, must match `[A-Za-z0-9_-]{1,64}`.
- `.sessions/` and `.memories/` are repo-relative, not relative to wherever the process started.

### 4. Browser relay (`computer-agent/steadesk/orchestrator/browser/relay.py`)
- `/extension` accepts only `chrome-extension://` origins and the pairing token from `~/.steadesk/relay_token`, which you paste into the extension's options page once.
- `/cdp` and the JSON endpoints require the relay's per-launch token (constant-time comparison).

### 5. Web fetch (`computer-agent/steadesk/orchestrator/tools/web_fetch_tool.py`)
- Redirects are followed manually, up to 3, and each target is validated before connecting.
- An address is allowed only if it is globally routable. IPv4-mapped (`::ffff:10.0.0.1`) and 6to4 addresses are unwrapped and checked.
- Bodies are streamed and cut off at 2 MB.

### 6. Secrets
- API keys are saved in the system keychain (macOS Keychain, Windows Credential Manager). `.env`, unencrypted but owner-only, is used only if there is no keychain or you put a key there yourself. Settings saves a key through the API, which checks it with its provider and never returns it. Shell commands run without the API keys or the API token in their environment, and commands that look like they read keys or logins (`.env`, `.ssh`, `printenv`...) ask first. That check matches names, so a broad search can still come across a secret. `python -m steadesk.cli setup` saves to the same place and only ever shows keys masked.
- `.credentials/` (LLM config, encrypted connector credentials) is created 0700 with 0600 files. Connector credentials are additionally encrypted with a key held in the OS keychain.
- On Windows, POSIX modes do not apply; files inherit the user-profile ACL.

### 7. Connectors (`computer-agent/steadesk/plugins/`)
- Most connect to the service's own server over HTTPS. Sign-in happens in your browser and returns to a server on 127.0.0.1 that exists only during the sign-in; `state` and PKCE tie the answer to that sign-in.
- Tokens are refreshed in the background, stored encrypted, and never shown to the model. A local connector starts without the API keys in its environment.

### 8. The desktop app
- Renderer pages run in Electron's sandbox with a strict content policy: no remote scripts, fonts or images.
- An update address is written into the app only when `STEADESK_UPDATE_URL` is set while packaging. Updates install when you quit or choose Restart, never during a task. macOS accepts only an update signed by the same developer.

### 9. Step screenshots and evals
- Replay screenshots (`.sessions/frames/<session>/`) can show anything that was on screen, including private content. **While a task runs, screenshots are sent to the AI provider you chose**, because that is how the model sees. The saved copies stay on this computer, are served only to token holders, have strictly validated file names, and are deleted with their chat or after the number of days set in Settings.
- The activity page and its export show your tasks, commands and approvals. Treat an exported file as private.
- The connector keychain key is created only when the first connector credential is saved; starting Steadesk without connectors does not touch the keychain.
- `python -m evals.run` auto-approves write actions (each task is told to stay in its temp folder, and every approval is recorded in `runs.jsonl`); never-run commands stay blocked. Run evals on a development machine or VM, or use `--approve ask`.

## Out of scope / known limits

- **This is not a sandbox.** Approved commands, desktop input and browser actions run with your user's full permissions. The approval prompt is the safety boundary; read it.
- **Judging clicks is a heuristic.** An unlabelled icon that the model describes wrongly runs without asking. Keep an eye on it: ⌘/Ctrl+Shift+. stops it from any app, and moving the mouse pauses it. What doesn't depend on labels: Steadesk's own window and blocked apps are never touched.
- **The shell classifier is a heuristic.** It is conservative (unknown means ask), but obfuscated commands could still be misjudged. Do not use "Work without asking" with untrusted inputs (unknown web pages, emails, documents).
- **Prompt injection is mitigated, not solved.** Content the agent reads can try to steer it; the approval step is what stops the harmful part.
- **DNS rebinding:** web fetch validates the resolved addresses, then connects separately, so a hostile DNS server could in principle answer differently the second time.
- **MCP connector tools** are judged by name only. Unknown names ask, but a tool that calls itself `get_…` and changes something would not be caught.
- **Off-limits folders** are matched in the paths and commands Steadesk can read. A script that builds the path itself would get past that check.
- **Installers are not signed or notarised yet.** An unsigned Windows build can't verify who made an update, only that the file matches the feed, so don't set an update address for unsigned builds.
- **Local malware** running as your user can read the token files. Steadesk does not defend against an already-compromised account.
- **The packaged app's `null` origin** is shared with sandboxed iframes; the token is what keeps them out.
