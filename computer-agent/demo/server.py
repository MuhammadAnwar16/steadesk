"""Backend for recording the README demo: everything is real except the model.

    STEADESK_DEMO_HOME=/some/empty/folder python -m demo.server

The normal API server, agent loop, tools, safety policy and approval flow run
for real: the commands below execute and the files really move. Only the
model's replies come from SCRIPT, so a recording costs nothing and never
changes. The app shows the model as "Scripted demo" and the cost as "n/a".

HOME is pointed at STEADESK_DEMO_HOME before anything else loads, and chats and
logs go there too, so your own files, chats and shell profile are not used.
macOS only (the script uses zsh commands). Normally started by
`npm run demo:record` in computer-ui.
"""

import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

MODEL = "scripted-demo"

INVOICES = {
    "invoice-014.csv": [("Design work", 1200), ("Hosting", 90)],
    "invoice-015.csv": [("Design work", 800), ("Stock photos", 45)],
    "invoice-016.csv": [("Workshop", 1500), ("Travel", 215)],
}
DRAFTS = ["draft-homepage-v1.txt", "draft-homepage-v2.txt"]


def create_files(home: Path) -> None:
    downloads = home / "Downloads"
    downloads.mkdir()
    for name, rows in INVOICES.items():
        (downloads / name).write_text("item,amount\n" + "".join(f"{item},{amount}\n" for item, amount in rows))
    for name in DRAFTS:
        (downloads / name).write_text("Old homepage copy\n")


def answer() -> str:
    totals = {name: sum(amount for _, amount in rows) for name, rows in INVOICES.items()}
    table = "\n".join(f"| {name} | ${total:,} |" for name, total in totals.items())
    return (
        f"The three invoices come to **${sum(totals.values()):,}**.\n\n"
        f"| Invoice | Total |\n|---|---|\n{table}\n\n"
        f"I moved the {len(DRAFTS)} old drafts to `Downloads/Archive`. The invoices are where you left them."
    )


# (what the model says, tool, arguments); no tool for a plan
SCRIPT = [
    ("I'll look at what's in Downloads first.", "shell", {"command": "ls ~/Downloads"}),
    ("Three invoices and two old drafts. I'll read the invoices.", "shell",
     {"command": "cat ~/Downloads/invoice-*.csv"}),
    ("Now I'll move the drafts. This changes files, so you'll be asked first.", "shell",
     {"command": "mkdir -p ~/Downloads/Archive && mv ~/Downloads/draft-*.txt ~/Downloads/Archive/"}),
    ("", "shell", {"command": "ls ~/Downloads ~/Downloads/Archive"}),
]


class ScriptedLLM:
    model_name = MODEL
    provider = "demo"

    def __init__(self) -> None:
        self.calls = 0

    def invoke(self, messages, tools=None):
        return self.invoke_stream(messages, tools)

    def invoke_stream(self, messages, tools=None, on_delta=None):
        from steadesk.llms.views import ChatLLMResponse, ToolCall

        time.sleep(0.9)
        done = self.calls >= len(SCRIPT)
        text, tool, args = (answer(), None, None) if done else SCRIPT[self.calls]
        self.calls += 1
        # A refused or failed command ends the script: the canned answer would be untrue.
        if done and not Path.home().joinpath("Downloads", "Archive", DRAFTS[0]).exists():
            text = "The drafts were not moved, so I stopped there."
        if on_delta:
            for word in text.split(" "):
                on_delta(word + " ")
                time.sleep(0.035)
        calls = None if done or tool is None else [ToolCall(id=f"demo{self.calls}", name=tool, arguments=args)]
        return ChatLLMResponse(content=text, tool_calls=calls)


def main() -> None:
    if sys.platform != "darwin":
        sys.exit("demo.server: macOS only")
    home = Path(os.environ.get("STEADESK_DEMO_HOME") or sys.exit("demo.server: set STEADESK_DEMO_HOME"))
    if not home.is_dir() or any(home.iterdir()):
        sys.exit(f"demo.server: {home} must be an existing, empty folder (has: {[p.name for p in home.iterdir()] if home.is_dir() else None})")
    create_files(home)
    os.environ["HOME"] = str(home)
    os.environ["STEADESK_HOME"] = str(home / ".steadesk")

    # Redirect storage before the routers import it.
    import steadesk.logs.contextwindow as contextwindow
    import steadesk.logs.logger as session_logger
    import steadesk.sessions as sessions
    import steadesk.sessions.store as session_module

    session_logger.LOGS_DIR = home / ".logs" / "sessions"
    contextwindow.CONTEXT_LOG_DIR = home / ".logs" / "context"
    sessions.session_store = session_module.session_store = session_module.SessionStore(home / ".sessions")

    import server   # loads the app first; the routers import it back
    from steadesk.api.routers import models, tasks

    tasks.build_runtime_llm = lambda **_: SimpleNamespace(llm=ScriptedLLM())
    models.PROVIDERS = [SimpleNamespace(id="demo", models=[SimpleNamespace(id=MODEL, label="Scripted demo")])]
    models.resolve_api_key = lambda _: SimpleNamespace(api_key="unused")
    models.load_llm_config = lambda: SimpleNamespace(provider="demo", model=MODEL)

    server.main()


if __name__ == "__main__":
    main()
