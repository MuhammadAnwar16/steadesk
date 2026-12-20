# Steadesk desktop app

The macOS and Windows app for [Steadesk](../README.md), a desktop AI agent that asks before it changes things. Built with Electron, React and TypeScript.

![An approval card: Steadesk asks before moving files](../computer-agent/docs/approval.png)

The app is the interface: chat, editable plans, approval cards, undo for file changes, saved and scheduled tasks, an activity log, a live view of the screen, step replay, and cost and budget controls. The agent itself is the Python backend in `computer-agent`, which the app starts and stops for you.

## Run it

Set up the backend first ([instructions](../README.md#install)). Then, with Node.js 22+:

```bash
npm install
npm run dev
```

To use a backend you started yourself, set `STEADESK_BACKEND_URL=http://127.0.0.1:8000`.

## Test and build

| Command | What it does |
|---|---|
| `npm run lint` | ESLint |
| `npm test` | Unit tests |
| `npm run build` | Type-check and build |
| `npm run test:e2e` | Runs the built app against a mock backend: task, approval, result, replay |
| `npm run dist:mac` / `npm run dist:win` | Bundle the backend and make a `.dmg` / `.exe`. Run on that OS |
| `npm run demo:record` | Re-record the README demo (macOS) |

The installers aren't signed. To let installed copies update themselves, package a signed build with `STEADESK_UPDATE_URL` set to the folder you upload `dist/` to; without it, updates are off.

Project structure and conventions: [AGENTS.md](AGENTS.md).

## License

[MIT](LICENSE). The connector logos belong to their owners and are not covered by it.
