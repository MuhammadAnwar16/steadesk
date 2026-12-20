<div align="center">

<img src="computer-ui/resources/icon.png" width="96" alt="">

# Steadesk

**The desktop AI agent that asks first.**

[![CI](https://github.com/MuhammadAnwar16/steadesk/actions/workflows/ci.yml/badge.svg)](https://github.com/MuhammadAnwar16/steadesk/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-2f6f64)](LICENSE)
![macOS and Windows](https://img.shields.io/badge/runs%20on-macOS%20%7C%20Windows-2f6f64)

[Install](#install) · [How it works](#how-it-works) · [Safety](#safety) · [Contributing](CONTRIBUTING.md)

</div>

Describe a task. Steadesk reads the screen, runs commands, edits files and spreadsheets, and uses the browser to get it done. Before it changes anything, it asks you.

![Steadesk totals three invoices, then waits for approval before moving files](computer-agent/docs/demo.gif)

<sub>The app, tools and approval are real, and the files really move. The model's replies are scripted so the recording is repeatable ([how it's made](CONTRIBUTING.md#recording-the-demo)).</sub>

> [!WARNING]
> Steadesk is an early version, and it is **not a sandbox**: what you approve runs with your permissions. It has been used mostly on macOS. The Windows app still needs testing. While a task runs, screenshots go to the AI provider you choose.

## What it does

- **Asks first.** Read-only commands run on their own. Anything that writes, deletes, installs, sends or pays waits for your approval. A short list of commands, such as disk formatting, never runs.
- **Undoes file changes.** Files it moves, edits or trashes with its file tool can be put back from the chat.
- **Stays under your control.** Edit its plan before it starts, message it while it works, pause it by moving the mouse, or stop it from any app with ⌘/Ctrl+Shift+.
- **Keeps out of places.** List the apps, folders and websites it may not touch. Password managers are on the list from the start.
- **Shows its work.** Watch the live screen, then replay a finished task step by step.
- **Keeps costs visible.** Every task shows its tokens and estimated cost, and can stop at a budget you set.

## Install

There are no installers to download yet, so run it from source. You need [Git](https://git-scm.com), [uv](https://docs.astral.sh/uv/), Node.js 22 or newer, and an Anthropic or OpenAI API key. uv installs Python 3.13 if you don't have it. **Model calls are billed to your key.**

```bash
git clone https://github.com/MuhammadAnwar16/steadesk.git
cd steadesk/computer-agent
uv sync

cd ../computer-ui
npm install
npm run dev          # opens the app and starts the backend for you
```

The app asks for your API key on first run and saves it in the system keychain.

**If Electron fails to start:** newer npm versions may skip install scripts. Allow the two this app needs, then rebuild: `npm approve-scripts electron esbuild && npm rebuild`.

**macOS** asks for **Accessibility** (to click and type) and **Screen Recording** (to take screenshots) in System Settings → Privacy & Security. You may need to reopen the app afterwards. `brew install fd ripgrep` makes file search faster but is optional.

**Windows** needs no extra permissions. The shell tool uses PowerShell.

**More:** [use it in a terminal, change provider or settings](computer-agent/README.md) · [connect GitHub, Linear, Notion, Google or Spotify](computer-agent/docs/connectors.md) · [build an installer](computer-ui/README.md#test-and-build)

## How it works

```mermaid
flowchart LR
  subgraph app["Desktop app (computer-ui/)"]
    UI["Chat, approvals,<br/>live view, replay"]
  end
  subgraph backend["Local backend (computer-agent/)"]
    API["FastAPI on 127.0.0.1<br/>token on every request"]
    LOOP["Agent loop"]
    GATE{"Risk policy"}
    TOOLS["Tools: shell, files, Excel,<br/>browser, desktop, connectors"]
    PLAT["Platform layer<br/>macOS / Windows"]
  end
  LLM["Model API<br/>Anthropic or OpenAI"]
  UI <-->|"HTTP + WebSocket"| API
  API <--> LOOP
  LOOP <-->|"messages and tool calls"| LLM
  LOOP --> GATE
  GATE -->|"read: runs"| TOOLS
  GATE -->|"write: asks you"| UI
  TOOLS --> PLAT
  TOOLS -->|"result"| LOOP
```

The loop sends the conversation to the model, checks each tool call it returns against the risk policy, runs it, and feeds the result back until the model says it is done. Only the platform layer knows which operating system it is on.

| Folder | What's in it |
|---|---|
| [`computer-agent/`](computer-agent) | The agent, tools, safety policy and local API. Python, FastAPI |
| [`computer-agent/evals/`](computer-agent/evals) | 29 real tasks with automatic checks. No results published yet |
| [`computer-ui/`](computer-ui) | The desktop app. Electron, React, TypeScript |

## Safety

An agent with a shell needs more than a list of forbidden words. Steadesk uses an allowlist: a command runs unattended only if every part of it is known to be read-only. Anything it doesn't recognise asks.

| Risk | What Steadesk does |
|---|---|
| The model makes a mistake, or follows instructions hidden in a page or file | Changes wait for approval; destructive system commands never run |
| A website tries to use the local API | Every request needs a random token made at launch; unknown origins are refused |
| Web fetch is pointed at your internal network | Every redirect is checked and private addresses are refused |
| Keys leak from disk | They are kept in the system keychain, and shell commands run without them |

These are guardrails, not guarantees. For example, risky clicks are recognised by their labels, which can miss one. [SECURITY.md](SECURITY.md) has the threat model, the known limits and how to report a problem privately.

**Privacy:** chats, screenshots and settings are stored on your computer. Your task, the conversation and screenshots go to the model provider you pick, and connectors talk to the services you connect. Usage analytics are off, and no analytics key is included.

## What's next

- Test on Windows: installer, Recycle Bin, keychain and control bar
- Signed installers for macOS and Windows
- Published evaluation results
- Local models, such as through Ollama

Want to help with one? See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE). You can use, change and sell it. In return, keep the copyright and license notice in copies or substantial parts of the code.

Parts are adapted from [Windows-Use](https://github.com/CursorTouch/Windows-Use), [Python-UIAutomation-for-Windows](https://github.com/yinkaisheng/Python-UIAutomation-for-Windows) (Apache 2.0) and [OpenClaw](https://github.com/openclaw/openclaw); see [THIRD_PARTY_NOTICES.md](computer-agent/THIRD_PARTY_NOTICES.md). Connector logos belong to their owners and aren't covered by this license.
