# Contributing to Steadesk

Thanks for helping. Bug reports, Windows testing, docs and code are all useful, and you don't need an API key for most of them.

- **Found a bug?** [Open an issue](https://github.com/MuhammadAnwar16/steadesk/issues/new/choose) with the steps to reproduce it.
- **Found a security problem?** [Report it privately](SECURITY.md#reporting-a-vulnerability), not in an issue.
- **Planning something big?** Open an issue first, so we can agree on it before you spend time.

Everyone is expected to follow the [code of conduct](CODE_OF_CONDUCT.md).

## Set up

You need [uv](https://docs.astral.sh/uv/) and Node.js 22 or newer. Fork the repository, then:

```bash
git clone https://github.com/<your-username>/steadesk.git
cd steadesk
git switch -c my-change

(cd computer-agent && uv sync)
(cd computer-ui && npm install)
```

`npm run dev` in `computer-ui` starts the app and the backend. If Electron fails to start, newer npm may have skipped its install script: run `npm approve-scripts electron esbuild && npm rebuild`.

## Find your way around

| To change | Look in |
|---|---|
| What needs approval | `computer-agent/steadesk/safety/` |
| A tool, such as files or Excel | `computer-agent/steadesk/orchestrator/tools/` |
| Clicking, typing, screenshots | `computer-agent/steadesk/platform/` |
| A model provider | `computer-agent/steadesk/llms/` |
| A connector | `computer-agent/steadesk/plugins/catalog.py` |
| The local API | `computer-agent/steadesk/api/` |
| The app's screens | `computer-ui/src/renderer/` |
| The app's windows, and starting the backend | `computer-ui/src/main/` |

The full guides are [computer-agent/AGENTS.md](computer-agent/AGENTS.md) and [computer-ui/AGENTS.md](computer-ui/AGENTS.md).

## Check your change

None of these need an API key or cost money.

```bash
# in computer-agent
uv run ruff check .
uv run python -m pytest -q

# in computer-ui
npm run lint
npm test
npm run build        # includes the type check
npm run test:e2e     # the built app against a mock backend
```

CI runs the same checks on macOS and Windows. The evaluation tasks in [`evals/`](computer-agent/evals/README.md) use a real model, are billed to your key and **approve changes automatically**, so run them only if you mean to, on a development machine or VM.

## Rules that matter here

1. **When in doubt, ask the user.** An action that isn't known to be read-only needs approval. Don't widen what runs unattended without a test for the risky cases.
2. **Safety changes need tests.** Include the bypass you are preventing. See `computer-agent/tests/test_safety.py`.
3. **Keep OS-specific code in `platform/`.** The rest of the backend must import on both systems.
4. **Keep private data out.** No keys, personal paths, real names or screenshots of your own desktop in code, tests, issues or commits.
5. **Credit what you copy.** Third-party code needs a compatible license and an entry in [THIRD_PARTY_NOTICES.md](computer-agent/THIRD_PARTY_NOTICES.md).

## Open a pull request

- Keep it to one change, and say what it does and how you checked it.
- Add a screenshot for UI changes, and a line under "Unreleased" in [CHANGELOG.md](CHANGELOG.md) if users will notice.
- Write commit messages as a short instruction, such as "Ask before emptying the Trash".
- AI-assisted code is fine. You are responsible for it, so read it and test it first.

## Recording the demo

On macOS, in `computer-ui`: `npm run build && npm run demo:record`. It runs the real app and backend in a temporary home folder with a scripted model ([demo/server.py](computer-agent/demo/server.py)), so it needs no API key and doesn't touch your files.

## License

By contributing, you agree that your work is released under the [MIT license](LICENSE). You keep your copyright.
