"""Risk rules for the mouse, the keyboard and the browser.

The shell policy can read a command; here the only evidence is what is about to be
clicked or typed into. The operating system's accessibility API (or the web page)
names the control, and the model says what it means to click. Either one sounding
like sending, deleting, paying or granting access is enough to ask.

This is a heuristic. An unlabelled icon that the model describes wrongly runs
without asking. What is certain, because it goes by the owning process and not by
a label: Steadesk's own window and the apps you blocked are never touched.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlsplit

from rapidfuzz import fuzz

from steadesk.safety.policy import Verdict, classify_shell
from steadesk.settings import Settings


@dataclass(frozen=True)
class Target:
    """What is under the pointer or has the keyboard focus, as far as the OS can tell."""

    app: str = ""
    pid: int = 0
    role: str = ""            # button | link | menuitem | text | ...
    label: str = ""
    secure: bool = False      # a password field
    default_button: str = ""  # what Enter would press in this window


TERMINALS = {
    "terminal", "iterm", "iterm2", "warp", "ghostty", "kitty", "alacritty", "wezterm", "hyper", "tabby",
    "script editor", "automator", "windowsterminal", "windows terminal", "cmd", "command prompt", "powershell",
    "windows powershell", "pwsh", "conhost", "openconsole", "mintty", "wt",
}
MESSENGERS = {
    "messages", "slack", "whatsapp", "telegram", "discord", "signal", "microsoft teams", "teams", "ms-teams",
    "messenger", "wechat", "line", "skype", "viber",
}
FILE_MANAGERS = {"finder", "explorer", "windows explorer", "file explorer"}

# Labels that act on the world when pressed. Matched at the start, so "Don't send",
# "Order by" and "Posted today" pass.
_RISKY = re.compile(
    r"^(?:(?:yes|ok|confirm|the|click|press)\b[\s,:-]*(?:and\s+)?)*"
    r"(?:"
    r"(?P<send>send|submit|post|publish|share|tweet|repost|reply)"
    r"|(?P<delete>delete|remove|erase|discard|empty (?:the )?(?:trash|bin|recycle bin)|move to (?:the )?(?:trash|bin|recycle bin)"
    r"|don[’']t save|format|reset|uninstall|wipe|clear all|overwrite|replace)"
    r"|(?P<pay>pay|buy|purchase|checkout|check out|place (?:your |the )?order|order now|complete (?:the )?(?:order|purchase)"
    r"|subscribe|start (?:free )?trial|donate|transfer|withdraw|book now|reserve|bid)"
    r"|(?P<grant>allow|authori[sz]e|grant|install|accept (?:all )?(?:terms|and)|agree|enable access|sign (?:the )?(?:document|contract))"
    r")(?![\w-])(?!\s+(?:code|filter|search|date|by)\b)",
    re.IGNORECASE,
)
_CONSEQUENCE = {
    "send": "Sends or publishes something",
    "delete": "Deletes or discards something",
    "pay": "May spend money",
    "grant": "Installs something or grants access",
}
_PAYMENT_FIELD = re.compile(r"card number|cvv|cvc|security code|expiry|iban|account number|sort code|routing number", re.IGNORECASE)
_CLICKABLE = {"button", "link", "menuitem", "checkbox", "radio", "tab", "popup", ""}


def _risk(*labels: str) -> tuple[str, str] | None:
    """(consequence, label) for the first label that sounds like it acts on the world."""
    for label in labels:
        label = " ".join((label or "").split())
        if m := _RISKY.match(label):
            return _CONSEQUENCE[m.lastgroup], label[:80]
    return None


def _ask(reason: str, summary: str, key: str = "") -> Verdict:
    return Verdict("write", reason, key=key, summary=summary, sensitive=True)


def own_pid() -> int:
    """The desktop app's process, which started this backend."""
    try:
        return int(os.environ.get("STEADESK_APP_PID") or 0)
    except ValueError:
        return 0


def app_is_blocked(name: str, settings: Settings) -> str | None:
    """The entry of the block list that covers this app. Tolerates the spelling slips the app tool does."""
    name = name.casefold().removesuffix(".exe").removesuffix(".app").strip()
    for blocked in settings.blocked_apps if name else ():
        b = blocked.casefold().removesuffix(".app").strip()
        if b == name or name.startswith(b + " ") or fuzz.ratio(b, name) >= 85:
            return blocked
    return None


def _off_limits(target: Target | None, settings: Settings) -> Verdict | None:
    if target is None:
        return None
    if target.pid and target.pid == own_pid():
        return Verdict("blocked", "this is Steadesk's own window, which only the user may operate", summary="Steadesk's own window",
                       hint="Bring the app you need to the front with the app tool, then take a screenshot.")
    if blocked := app_is_blocked(target.app, settings):
        return Verdict("blocked", f"the user doesn't let Steadesk use {blocked}", summary=f"Use {blocked}")
    return None


# ── Desktop ──────────────────────────────────────────────────────────────

INPUT_ACTIONS = {"click", "type", "scroll", "drag", "shortcut", "hold_key", "multi_select", "multi_edit"}


def classify_desktop(args: dict[str, Any], desktop, settings: Settings) -> Verdict:
    """Judge one mouse or keyboard action by what it is about to hit."""
    action = args.get("action")
    if action not in INPUT_ACTIONS:
        return Verdict("read")

    if action in ("click", "multi_select", "multi_edit"):
        spots = [args.get("loc")] if action == "click" else [tuple(e)[:2] for e in args.get("elements") or []]
        for loc in spots:
            target = desktop.target_at(loc)
            if verdict := _off_limits(target, settings):
                return verdict
            if action == "multi_edit":
                if verdict := _typing(target, "", enter=False):
                    return verdict
            elif args.get("button", "left") == "left":
                if verdict := _click(target, str(args.get("target") or "") if action == "click" else ""):
                    return verdict
        return Verdict("read")

    if action in ("scroll", "drag"):
        start = desktop.target_under_cursor() if action == "drag" or not args.get("loc") else None
        end = desktop.target_at(args["loc"]) if args.get("loc") else None
        for target in (start, end):
            if verdict := _off_limits(target, settings):
                return verdict
        if action == "drag" and any(t and t.app.casefold() in FILE_MANAGERS for t in (start, end)):
            return _ask("Dragging in a file manager can move or delete files",
                        f"Drag {start.label or 'the item under the pointer' if start else 'an item'}"
                        f" to {end.label or end.app if end else 'another place'}")
        return Verdict("read")

    target = desktop.focused_target()
    if verdict := _off_limits(target, settings):
        return verdict
    text = str(args.get("text") or "")
    if action == "type":
        return _typing(target, text, enter=args.get("press_enter") == "true" or "\n" in text) or Verdict("read")
    keys = set(desktop.map_shortcut([k for k in text.split("+") if k.strip()]))
    return _keys(target, keys, text) or Verdict("read")


def _click(target: Target | None, declared: str) -> Verdict | None:
    role, label, app = (target.role, target.label, target.app) if target else ("", "", "")
    # Words inside a document aren't buttons, but the model's own description always counts.
    found = _risk(declared, label if role in _CLICKABLE else "")
    if not found:
        return None
    reason, name = found
    where = f" in {app}" if app else ""
    return _ask(reason, f"Click “{name}”{where}", key=f"gui:click:{app.casefold()}:{name.casefold()}")


def _in_terminal(target: Target) -> bool:
    return target.app.casefold().removesuffix(".exe") in TERMINALS or "terminal" in target.label.casefold()


def _typing(target: Target | None, text: str, enter: bool) -> Verdict | None:
    if target is None:
        return None
    if target.secure:
        return _ask("This is a password field", f"Type {len(text) or 'some'} characters into a password field in {target.app or 'an app'}")
    if _PAYMENT_FIELD.search(target.label):
        return _ask("This looks like a payment detail", f"Fill in “{target.label[:80]}” in {target.app}")
    if _in_terminal(target):
        judged = classify_shell(text) if text else None
        if judged and judged.tier == "blocked":
            return judged
        # No "always allow": that would cover every future command.
        return _ask(f"Typed into {target.app}, this runs as a command", text.strip() or f"Type into {target.app}")
    return _enter(target, text) if enter else None


def _enter(target: Target, text: str = "") -> Verdict | None:
    if target.app.casefold() in MESSENGERS:
        return _ask("Enter sends the message", f"Send in {target.app}" + (f": {text.strip()[:300]}" if text.strip() else ""))
    focused = target.label if target.role in ("button", "link", "menuitem") else ""
    if found := _risk(focused, target.default_button):
        return _ask(found[0], f"Press “{found[1]}” in {target.app}")
    return None


def _keys(target: Target | None, keys: set[str], text: str) -> Verdict | None:
    app = target.app if target else ""
    main = keys - {"ctrl", "command", "shift", "alt", "option", "win"}
    command = keys & {"ctrl", "command"}
    if target and _in_terminal(target) and (main & {"enter", "return"} or (command and "v" in main) or keys >= {"shift", "insert"}):
        return _ask(f"In {app}, this runs a command", f"Press {text} in {app}")
    if command and main & {"enter", "return"}:
        return _ask("This shortcut often sends or submits", f"Press {text}" + (f" in {app}" if app else ""))
    if app.casefold() in {"mail", "outlook", "microsoft outlook"} and (keys >= {"command", "shift", "d"} or keys >= {"alt", "s"}):
        return _ask("This shortcut sends the email", f"Press {text} in {app}")
    if app.casefold() in FILE_MANAGERS and main & {"delete", "backspace"}:
        return _ask("Deletes the selected files", f"Press {text} in {app}")
    if "win" in keys and "r" in main:
        return _ask("Opens the Run box, which starts programs", f"Press {text}")
    if target and main & {"enter", "return", "space"}:
        return _enter(target) if main & {"enter", "return"} or target.role == "button" else None
    return None


# ── Browser ──────────────────────────────────────────────────────────────

# Leaving a blocked page must stay possible.
_LEAVING = {"start", "stop", "status", "navigate", "go_back", "tabs", "open_tab", "focus_tab", "close_tab", "resize"}


def site_is_blocked(url: str, settings: Settings) -> str | None:
    host = (urlsplit(url if "://" in url else f"https://{url}").hostname or "").removeprefix("www.").lower()
    return next((s for s in settings.blocked_sites if host == s or host.endswith("." + s)), None)


async def classify_browser(args: dict[str, Any], browser, settings: Settings) -> Verdict:
    action = args.get("action")
    if url := str(args.get("url") or "").strip():
        if site := site_is_blocked(url, settings):
            return Verdict("blocked", f"the user doesn't let Steadesk use {site}", summary=f"Open {url}")
        scheme = urlsplit(url).scheme.lower()
        if scheme == "file" and (folder := mentions_blocked_folder(unquote(url), settings)):
            return Verdict("blocked", f"the user doesn't let Steadesk use {folder}", summary=f"Open {url}")
        if scheme and scheme not in ("http", "https", "about"):
            return _ask("Opens something other than a web page", f"Open {url}")
    if action in _LEAVING:
        return Verdict("read")

    page_url = browser.current_url()
    if site := site_is_blocked(page_url, settings) if page_url else None:
        return Verdict("blocked", f"the user doesn't let Steadesk use {site}", summary=f"Use {site}",
                       hint="Leave the page with go_back or navigate.")
    host = urlsplit(page_url).hostname or "the page" if page_url else "the page"

    if action == "evaluate":
        return Verdict("write", "Runs a script on the page", key="browser:evaluate", summary=str(args.get("js") or ""))
    if action == "upload":
        return _ask(f"Sends files to {host}", "Upload " + ", ".join(map(str, args.get("paths") or [])))
    if action == "dialog" and args.get("accept"):
        return _ask("Says yes to the page's next question", f"Accept the next dialog on {host}")

    refs = ([f.get("ref") for f in args.get("fields") or [] if isinstance(f, dict)] if action == "fill"
            else [args.get("start_ref"), args.get("end_ref")] if action == "drag" else [args.get("ref")])
    if action not in ("click", "type", "fill", "press_key", "select_option"):
        return Verdict("read")
    key = str(args.get("key") or "").split("+")[-1].lower()
    if action == "press_key" and key not in ("enter", "space", " "):
        return Verdict("read")

    for ref in refs:
        info = await browser.describe(ref, args.get("element"))  # no ref: the focused element
        label = info.get("label", "")
        if action in ("type", "fill"):
            if info.get("type") == "password":
                return _ask("This is a password field", f"Type into a password field on {host}")
            if _PAYMENT_FIELD.search(label):
                return _ask("This looks like a payment detail", f"Fill in “{label[:80]}” on {host}")
        if action == "click" or (action == "press_key" and info.get("clickable")):
            if found := _risk(label):
                return _ask(found[0], f"Click “{found[1]}” on {host}", key=f"browser:click:{host}:{found[1].casefold()}")
        # Enter in a field presses its form's button
        if (action == "type" and args.get("submit")) or (action == "press_key" and key == "enter"):
            if found := _risk(info.get("submit", "")):
                return _ask(found[0], f"Press “{found[1]}” on {host}")
    return Verdict("read")


# ── Folders, and apps opened another way ─────────────────────────────────


def mentions_blocked_folder(text: str, settings: Settings) -> str | None:
    """The blocked folder a command or path names. Goes by the text, so a link to it elsewhere isn't caught."""
    home = os.path.expanduser("~")
    plain = re.sub(r"\\(?=[ ()'&])", "", text).replace("\\", "/")
    plain = re.sub(r"~(?=/|\s|$|[\"'])|\$\{?HOME\}?|\$env:USERPROFILE|%USERPROFILE%", home.replace("\\", "/"), plain, flags=re.IGNORECASE)
    plain = re.sub(r"[\"']", "", plain).casefold()
    for folder in settings.blocked_folders:
        full = os.path.expanduser(folder).replace("\\", "/").rstrip("/").casefold()
        names = [full]
        # Commands start in the home folder, so `cat Documents/Private/x` names it too
        prefix = home.replace("\\", "/").casefold() + "/"
        if full.startswith(prefix):
            names.append(full.removeprefix(prefix))
        for name in names:
            if name and re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", plain):
                return folder
    return None


def off_limits(tool: str, args: dict[str, Any], settings: Settings) -> Verdict | None:
    """Blocked apps, folders and sites reached through the other tools."""
    no = "the user doesn't let Steadesk use "
    if tool == "app" and args.get("mode") in ("launch", "switch"):
        if blocked := app_is_blocked(str(args.get("name") or ""), settings):
            return Verdict("blocked", no + blocked, summary=f"Open {blocked}")
    if tool == "shell":
        command = str(args.get("command") or "")
        if re.search(r"\b(open|osascript|start|start-process|saps|explorer|ii|invoke-item)\b", command, re.IGNORECASE):
            for blocked in settings.blocked_apps:
                if re.search(rf"(?<!\w){re.escape(blocked)}(?!\w)", command, re.IGNORECASE):
                    return Verdict("blocked", no + blocked, summary=command)
        if folder := mentions_blocked_folder(command, settings):
            return Verdict("blocked", no + folder, summary=command)
    if tool == "web_fetch" and (site := site_is_blocked(str(args.get("url") or ""), settings)):
        return Verdict("blocked", no + site, summary=f"Read {args.get('url')}")
    if tool == "files" and (folder := _blocked_folder_of(args, settings)):
        return Verdict("blocked", no + folder, summary=f"Change files in {folder}")
    if tool == "excel" and settings.blocked_folders:
        if folder := next((f for v in _strings(args) if (f := mentions_blocked_folder(v, settings))), None):
            return Verdict("blocked", no + folder, summary=f"Use {folder}")
    return None


def _blocked_folder_of(args: dict[str, Any], settings: Settings) -> str | None:
    """The blocked folder a files call works in, or takes along with a folder around it."""
    from steadesk.orchestrator.tools.files_tool import resolve

    def plain(path: Path) -> Path:
        return Path(str(path).casefold())

    for item in args.get("items") or []:
        if not isinstance(item, dict):
            continue
        path = plain(resolve(str(item.get("path") or "")))
        to = plain(resolve(str(item["to"]))) if item.get("to") else None
        for folder in settings.blocked_folders:
            full = plain(resolve(folder))
            if path.is_relative_to(full) or (to and to.is_relative_to(full)):
                return folder
            if full.is_relative_to(path) and args.get("action") in ("move", "copy", "trash"):
                return folder
    return None


def _strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)
