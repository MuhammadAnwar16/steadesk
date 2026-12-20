# Steadesk backend

The agent, its tools and the local API, in Python. The desktop app in [`computer-ui`](../computer-ui) starts it for you. Start with the [main README](../README.md).

```bash
uv sync
uv run python -m steadesk.cli setup                # save an API key (the app can also do this)
uv run python main.py                              # use the agent in a terminal
uv run python server.py                            # only the API, on 127.0.0.1:8000
uv run python -m pytest -q                         # no API key or GUI needed
uv run ruff check .
STEADESK_LOG_LEVEL=DEBUG uv run python server.py   # log every model call and tool result
```

Module guide: [AGENTS.md](AGENTS.md). Connectors: [docs/connectors.md](docs/connectors.md). Threat model: [SECURITY.md](../SECURITY.md).

## Configuration

| Command | What it does |
|---|---|
| `uv run python -m steadesk.cli setup` | Save an API key and pick a model |
| `uv run python -m steadesk.cli select` | Switch provider or model |
| `uv run python -m steadesk.cli show` | Show the current setup and which keys were found |
| `uv run python -m steadesk.cli clear` | Remove a saved key |

| Provider | Key variable | Default model | Reasoning setting |
|---|---|---|---|
| Anthropic | `ANTHROPIC_API_KEY` (or `CLAUDE_API_KEY`) | `claude-opus-5-5` | `effort`: low / medium / high (default) / xhigh / max |
| OpenAI | `OPENAI_API_KEY` | `gpt-5.4` | `reasoning_effort`: low / medium (default) / high |

Environment variables win over `.env`. Other settings:

- **Excel:** works on files directly, without Excel installed. Steadesk won't overwrite a workbook with charts, pivot tables or macros, because the file library would drop them; it saves a copy. On Windows, `STEADESK_EXCEL_BACKEND=xlwings` drives a live Excel window instead.
- **Browser extension:** paste `~/.steadesk/relay_token` into the extension's options page once.
- **Local data:** chats and replay screenshots are saved in `.sessions/` (installed app: `~/.steadesk`) and are deleted with the chat. API keys are in the system keychain (add or remove them in Settings), connector logins in `.credentials/` (encrypted). None of these are committed.

## Evaluation

`evals/` holds 29 tasks: files, shell and data, Excel, web and desktop. Each one runs the real agent in a fresh folder, then checks what it left behind. Tests confirm that every task fails before the work is done and passes after a reference solution.

<!-- evals:start -->
No published results yet. Run `uv run python -m evals.run --repeat 3 --update-readme` to fill this in.
<!-- evals:end -->

Details: [evals/README.md](evals/README.md).

## License

[MIT](LICENSE), with adapted third-party code listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
