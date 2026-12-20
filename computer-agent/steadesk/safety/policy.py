"""Risk tiers for agent actions.

Every tool call is sorted into one of three tiers before it runs:

    read     runs automatically (looking around: listing, reading, searching)
    write    needs the user's approval (deleting, writing, installing, registry,
             network/system changes, running other programs, sending data out)
    blocked  never runs (shutdown, disk formatting, boot config, ...)

Shell commands are judged by an allowlist: a command runs automatically only if
every command in it (each pipeline stage, each `;`/`&&` segment, each `$(...)`)
is a known read-only command and nothing is redirected into a file. Anything the
classifier does not recognise is treated as `write`, so a new or obscure command
asks first instead of slipping through.
"""

from __future__ import annotations

import glob
import itertools
import os
import re
import shlex
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from steadesk.orchestrator.shellmiddleware.command_safety import CommandGuard

Tier = Literal["read", "write", "blocked"]


@dataclass(frozen=True)
class Verdict:
    tier: Tier
    reason: str = ""
    # Key used by "always allow in this chat": approving once covers later calls
    # with the same key (e.g. every `Copy-Item`, or every `gmail__send_email`).
    key: str = ""
    summary: str = ""
    # Deletes, sends, pays or reveals: asks even in "work without asking"
    sensitive: bool = False
    # Blocked actions only: what the agent should do instead
    hint: str = ""
    # What will change, for the approval card: {"path", "to"?, "note"?} or a text's {"path", "before", "after"}
    changes: list[dict] = field(default_factory=list, compare=False)


# ── Shell ────────────────────────────────────────────────────────────────

# Read-only PowerShell cmdlets by verb, and read-only commands by name (PowerShell
# aliases, Windows tools and the POSIX tools used on macOS).
READ_VERBS = {
    "get", "select", "where", "sort", "measure", "format", "test", "resolve",
    "convertto", "convertfrom", "compare", "group", "find", "search", "show",
    "join", "split", "out",  # out-string / out-host; out-file is handled below
}
READ_COMMANDS = {
    # PowerShell aliases and helpers
    "dir", "ls", "gci", "gc", "cat", "type", "gi", "gp", "gl", "pwd", "echo", "write-output",
    "write-host", "foreach-object", "%", "?", "foreach", "where", "select", "sort", "measure",
    "fl", "ft", "fw", "gm", "gps", "ps", "gsv", "history", "h", "cls", "clear", "tee-object",
    "write-verbose", "write-information", "start-sleep", "sleep", "cd", "chdir", "sl",
    "set-location", "push-location", "pop-location", "pushd", "popd", "out-null",
    # Search tools the agent is told to use
    "fd", "rg", "findstr", "where.exe",
    # Windows info tools
    "whoami", "hostname", "ipconfig", "systeminfo", "tasklist", "ver", "tree", "wmic",
    "driverquery", "getmac", "nslookup", "ping", "tracert", "netstat", "chcp",
    # POSIX (macOS/Linux)
    "head", "tail", "less", "more", "wc", "grep", "egrep", "fgrep", "file", "stat", "du", "df",
    "which", "whereis", "uname", "date", "cal", "uptime", "id", "groups", "printenv",
    "sw_vers", "mdfind", "mdls", "sort", "uniq", "cut", "tr", "basename", "dirname", "realpath",
    "readlink", "true", "false", "test", "[", "jq", "diff", "cmp", "md5", "shasum", "sha256sum",
    "md5sum", "awk", "column", "nl", "xxd", "hexdump", "strings", "lsof", "vm_stat",
    "system_profiler",
}
# Commands that are read-only only without certain flags.
CONDITIONAL_READ = {
    "find": re.compile(r"\s-(delete|exec|execdir|ok|okdir|fprint|fls)\b"),
    "sed": re.compile(r"\s-i\b|\s--in-place\b"),
    "wmic": re.compile(r"\b(call|delete|create|set)\b", re.IGNORECASE),
    "awk": re.compile(r"system\s*\(|>\s*\""),
    "sort": re.compile(r"\s-o\b"),
    "tee-object": re.compile(r"-filepath|-literalpath|\s-file\b", re.IGNORECASE),
    "out": re.compile(r"^out-(file|printer)\b", re.IGNORECASE),
    "fd": re.compile(r"\s(-x|-X|--exec|--exec-batch)\b"),
    "rg": re.compile(r"\s--pre\b"),
}

# .NET types whose static members only read.
SAFE_STATIC_TYPES = {
    "math", "system.math", "datetime", "system.datetime", "timespan", "guid", "string", "char",
    "int", "double", "convert", "system.convert", "io.path", "system.io.path", "environment",
    "system.environment", "regex", "text.regularexpressions.regex", "uri", "version", "bitconverter",
}
_STATIC_CALL = re.compile(r"\[\s*([\w.]+)\s*\]\s*::\s*(\w+)", re.IGNORECASE)
_SAFE_ENV_MEMBERS = {"getfoldername", "getfolderpath", "getenvironmentvariable", "machinename", "username",
                     "osversion", "currentdirectory", "newline", "is64bitoperatingsystem", "processorcount",
                     "getlogicaldrives", "tickcount", "userdomainname", "systemdirectory", "version"}
_MUTATING_METHOD = re.compile(
    r"\.(delete|moveto|copyto|kill|write\w*|create\w*|remove\w*|set\w*|replace|encrypt|decrypt|"
    r"start|stop|invoke\w*|save\w*|append\w*|open\w*|clear|refresh|execute\w*|upload\w*|download\w*)\s*\(",
    re.IGNORECASE,
)

REASONS = [
    (re.compile(r"^(remove-item|rm|del|erase|rd|rmdir|ri|rmdir)$"), "Deletes files or folders"),
    (re.compile(r"^(set-content|add-content|out-file|new-item|ni|mkdir|md|copy-item|cp|copy|move-item|mv|move|rename-item|ren|touch|tee)$"), "Creates or changes files"),
    (re.compile(r"^(winget|choco|scoop|msiexec|pip|pip3|npm|brew|apt|apt-get|install-package|install-module|uv)$"), "Installs or removes software"),
    (re.compile(r"^(reg|set-itemproperty|new-itemproperty|remove-itemproperty|defaults)$"), "Changes system settings or the registry"),
    (re.compile(r"^(invoke-webrequest|iwr|invoke-restmethod|irm|curl|wget|start-bitstransfer|scp|ssh|ftp|net|netsh|set-netfirewallrule|new-netfirewallrule)$"), "Network access or network configuration"),
    (re.compile(r"^(stop-process|kill|taskkill|stop-service|restart-service|set-service|start-service|pkill|killall|launchctl)$"), "Stops or changes running processes or services"),
    (re.compile(r"^(start-process|saps|start|invoke-item|ii|open|explorer|cmd|powershell|pwsh|bash|sh|zsh|python|python3|node|osascript|wscript|cscript|rundll32|mshta)$"), "Runs another program"),
    (re.compile(r"^(invoke-expression|iex|invoke-command|icm|&|\.)$"), "Runs dynamically built code"),
    (re.compile(r"^(set-executionpolicy|runas|sudo|su|chmod|chown|icacls|takeown|attrib|set-acl)$"), "Changes permissions or elevates privileges"),
    (re.compile(r"^(set-clipboard|scb)$"), "Changes the clipboard"),
]

_SEGMENT_SPLIT = re.compile(r"\|\||&&|[|;\n\r]|\$\(|`\(|\(|\)|\{|\}")
# POSIX shells also run `backtick` substitutions (in PowerShell a backtick is an escape).
_SEGMENT_SPLIT_POSIX = re.compile(r"\|\||&&|[|;&\n\r`]|\$\(|<\(|>\(|\(|\)|\{|\}")
_REDIRECT = re.compile(r"(?<![0-9&])>>?+(?!\s*(?:\$null|/dev/null))(?!\s*&)|\b[1-6*]>>?+(?!\s*(?:\$null|/dev/null))(?!\s*&)")
_ASSIGNMENT = re.compile(r"^\$[\w:]+\s*[+\-]?=")
_STRINGS = re.compile(r"'[^']*'|\"(?:[^\"`]|`.)*\"")


def _strip_strings(command: str, posix: bool = False) -> str:
    """Blank out quoted strings so their content is not mistaken for commands.

    A double-quoted string containing `$(` runs that code, so it is left as is.
    """
    def blank(m: re.Match) -> str:
        text = m.group(0)
        if text.startswith('"') and ("$(" in text or (posix and "`" in text)):
            return text
        return text[0] + " " * (len(text) - 2) + text[-1]
    return _STRINGS.sub(blank, command)


def _command_name(segment: str) -> str:
    segment = segment.strip()
    # `$x = Get-Thing` -> judge the right-hand side.
    m = _ASSIGNMENT.match(segment)
    if m:
        segment = segment[m.end():].strip()
    if not segment:
        return ""
    token = segment.split()[0].lower()
    if token.startswith(".") and len(token) > 1:
        return ""  # member access on a previous expression, e.g. `(Get-PSDrive).Root`
    if token.startswith("$") or token[:1].isdigit() or token[:1] in "'\"@[":
        return ""  # a value, variable, array or hashtable, not a command
    return token


def _segment_tier(segment: str) -> tuple[Tier, str, str]:
    """Return (tier, reason, command name) for one simple command."""
    name = _command_name(segment)
    if not name:
        return "read", "", ""
    bare = name.removesuffix(".exe") if name != "where.exe" else name
    verb = bare.split("-", 1)[0] if "-" in bare else ""
    cond = CONDITIONAL_READ.get(bare) or (CONDITIONAL_READ["out"] if verb == "out" else None)
    if cond and cond.search(segment.strip() if verb == "out" else segment):
        return "write", _reason_for(bare) or f"`{bare}` with options that change things", bare
    if cond is not None or bare in READ_COMMANDS or verb in READ_VERBS:
        return "read", "", bare
    return "write", _reason_for(bare) or f"`{bare}` is not on the read-only list", bare


def _reason_for(name: str) -> str:
    for pattern, reason in REASONS:
        if pattern.match(name):
            return reason
    return ""


# Files and variables that hold keys or logins. Reading them changes nothing, but
# puts the secret in front of the model, so that asks first. A heuristic: a broad
# search can still come across a secret.
_SECRETS = re.compile(
    r"\.env\b(?!ironment)|\.credentials\b|\.steadesk\b|api_token\b|\.ssh\b|\.aws\b|\.gnupg\b|\.netrc\b|\.npmrc\b|"
    r"\.kube\b|\bid_(rsa|ed25519|ecdsa)\b|\.(pem|p12|pfx|keychain-db)\b|"
    r"[A-Z0-9]_?(API_?KEY|TOKEN|SECRET|PASSWORD)\b|\bprintenv\b|\bfind-(?:generic|internet)-password\b|\bcmdkey\b|\benv:(?:\\|/|\*|\s|$)",
    re.IGNORECASE,
)


# Files that run by themselves later: shell profiles, login items, scheduled jobs
_STARTUP = re.compile(
    r"\.(zshrc|zprofile|zshenv|zlogin|bashrc|bash_profile|profile)\b|Launch(Agents|Daemons)\b|\bcrontab\b|\.git[/\\]hooks\b|"
    r"Start Menu[/\\]Programs[/\\]Startup|\$PROFILE\b|CurrentVersion\\Run",
    re.IGNORECASE,
)

# `ps eww`, `ps auxe` and `ps -E` print other programs' environment variables
_PS_ENV = re.compile(r"\bps\b(?:\s+[^\s|;&]+)*?\s+(?:-\w*E\w*|[a-z]{0,5}e[a-z]{0,5})(?=\s|$|[|;&])")
_DELETES = re.compile(r"^Deletes")


def classify_shell(command: str, posix: bool | None = None) -> Verdict:
    """posix: zsh/bash rules (default: True everywhere except Windows)."""
    if posix is None:
        posix = sys.platform != "win32"
    summary = command.strip()
    blocked, why = CommandGuard.classify(command)
    if blocked == "block":
        return Verdict("blocked", why, summary=summary)

    text = _strip_strings(command, posix)
    changing: list[tuple[str, str]] = []
    if _REDIRECT.search(text):
        changing.append(("Writes command output to a file", "redirect"))
    for type_name, member in _STATIC_CALL.findall(text):
        t, m = type_name.lower(), member.lower()
        if t not in SAFE_STATIC_TYPES or (t.endswith("environment") and m not in _SAFE_ENV_MEMBERS):
            changing.append((f"Calls .NET [{type_name}]::{member} directly", f"[{t}]"))
    if _MUTATING_METHOD.search(text):
        changing.append(("Calls a method that can change files, processes or settings", "method"))

    for segment in (_SEGMENT_SPLIT_POSIX if posix else _SEGMENT_SPLIT).split(text):
        tier, reason, name = _segment_tier(segment)
        if tier == "write":
            changing.append((reason, name))
    secret = bool(_SECRETS.search(command) or _PS_ENV.search(command))
    startup = bool(_STARTUP.search(command))
    if not changing:
        if secret:
            return Verdict("write", "May read passwords or keys", key="shell:secrets", summary=summary, sensitive=True)
        return Verdict("read", summary=summary)
    # Deleting is the part to mention and to ask about, wherever it stands in the line
    deletes = [c for c in changing if _DELETES.search(c[0]) or c[1] == "find" and "-delete" in command]
    reason = (deletes or changing)[0][0]
    # "Always allow" covers these commands together, not a later line that adds another one
    name = "+".join(sorted({n for _, n in changing}))
    # Fall back to the guard's wording only when we have nothing more specific.
    if blocked == "confirm" and reason.startswith("`"):
        reason = why[:1].upper() + why[1:]
    return Verdict("write", reason, key=f"shell:{name}" + (":secrets" if secret else "") + (":startup" if startup else ""), summary=summary,
                   sensitive=bool(deletes) or secret or startup, changes=affected_files(command) if posix else [])


# ── Other tools ──────────────────────────────────────────────────────────

_FILE_VERBS = {"move": "Move", "copy": "Copy", "trash": "Move to the Trash:", "make_folder": "Make folder", "write": "Write"}
_MAX_TEXT = 20_000


def _short(path) -> str:
    home = str(Path.home())
    text = str(path)
    return "~" + text[len(home):] if text == home or text.startswith(home + os.sep) else text


def _start_of(path: Path) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read(_MAX_TEXT)


def classify_files(args: dict[str, Any]) -> Verdict:
    """Every file change asks; trashing and anything near keys or logins asks in trust mode too."""
    from steadesk.orchestrator.tools.files_tool import resolve

    action = str(args.get("action") or "")
    items = [i for i in args.get("items") or [] if isinstance(i, dict) and i.get("path")]
    if not items:
        return Verdict("read")  # the tool itself reports the mistake
    verb = _FILE_VERBS.get(action, action)
    paths = [(resolve(str(i["path"])), resolve(str(i["to"])) if i.get("to") else None) for i in items]
    secret = any(_SECRETS.search(str(p)) for pair in paths for p in pair if p)
    if action == "write":
        path, after = paths[0][0], str(args.get("content") or "")
        try:
            before = _start_of(path) if path.is_file() else None
            changes = [{"path": _short(path), "before": before, "after": after[:_MAX_TEXT]}]
        except (OSError, UnicodeDecodeError):
            changes = [{"path": _short(path), "before": None, "after": after[:_MAX_TEXT], "note": "current content can't be shown"}]
        reason = "Replaces the content of a file" if path.exists() else "Creates a file"
    else:
        changes = [{"path": _short(a), **({"to": _short(b)} if b else {})} for a, b in paths]
        reason = {"trash": "You can put these back"}.get(action, "You can undo this afterwards")
    first = changes[0]
    summary = f"{verb} {first['path']}" + (f" → {first['to']}" if first.get("to") else "")
    if len(changes) > 1:
        summary = f"{verb} {len(changes)} items"
    startup = any(_STARTUP.search(str(p)) for pair in paths for p in pair if p)
    if secret or startup:
        reason = "Touches files that may hold keys or logins" if secret else "Changes what runs by itself later"
    return Verdict("write", reason, summary=summary, changes=changes,
                   key=f"files:{action}" + (":sensitive" if secret or startup else ""), sensitive=secret or startup or action == "trash")


def affected_files(command: str, limit: int = 200) -> list[dict]:
    """The files a plain rm, mv or cp will touch, with wildcards filled in. Empty for anything less simple."""
    if re.search(r"[|;&<>`\n]|\$\(", command):
        return []
    try:
        words = shlex.split(command)
    except ValueError:
        return []
    if not words or words[0] not in ("rm", "mv", "cp", "rmdir"):
        return []
    name, home = words[0], Path.home()
    paths: list[str] = []
    for word in words[1:]:
        if word.startswith("-"):
            continue
        full = str(home / os.path.expanduser(os.path.expandvars(word)))
        paths += sorted(glob.glob(full)) or [full]
    target = paths.pop() if name in ("mv", "cp") and len(paths) > 1 else None
    out = []
    for p in paths[:limit]:
        change = {"path": _short(p)}
        if target:
            change["to"] = _short(target)
        if not os.path.lexists(p):
            change["note"] = "not found"
        elif os.path.isdir(p) and name == "rm":
            count = sum(1 for _ in itertools.islice(Path(p).rglob("*"), 1000))
            change["note"] = f"folder with {'1000 or more' if count == 1000 else count} item{'' if count == 1 else 's'}"
        out.append(change)
    if len(paths) > limit:
        out.append({"path": f"and {len(paths) - limit} more"})
    return out


# MCP connector tools are named `{connector}__{tool}`. Their names are the only
# signal available, so anything that sounds like it changes or sends something asks.
# Connector tools come from outside, so only names that clearly say "read" pass without asking.
_MCP_READ = frozenset("check count describe diff fetch find get list lookup query read retrieve search show view whoami".split())
_MCP_WRITE = frozenset(
    "add append apply approve archive assign book cancel clear close comment copy create delete disable dismiss draft duplicate "
    "edit empty enable execute fork forward import insert invite label mark merge modify move mute patch pause pay play post "
    "publish purge push put rename remove reopen reply request reset respond restore resume revoke run save schedule send set "
    "share skip star start stop submit subscribe sync transfer trash trigger turn undo unlabel unsubscribe update upload upsert "
    "write".split())
# Asked about even when the user said not to ask: what reaches other people, costs money or is gone afterwards
_MCP_MILD = frozenset("add append create draft edit insert label mark pause play rename save set skip star unlabel update write".split())


def classify_connector(tool_name: str, args: dict[str, Any]) -> Verdict:
    connector, action = tool_name.split("__", 1)
    words = set(re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", action).lower().replace("-", "_").split("_"))
    changing = words & _MCP_WRITE
    if not changing and words & _MCP_READ:
        return Verdict("read", summary=f"{connector}: {action}")
    return Verdict(
        "write",
        f"Acts on your {connector} account ({re.sub('[_-]+', ' ', action)})",
        key=f"mcp:{tool_name}",
        summary=f"{connector}: {action}({_short_args(args)})",
        sensitive=not changing or not changing <= _MCP_MILD,
    )


def classify(tool_name: str, args: dict[str, Any]) -> Verdict:
    """Sort one tool call into a risk tier."""
    if tool_name == "shell":
        return classify_shell(str(args.get("command", "")))

    if "__" in tool_name:
        return classify_connector(tool_name, args)

    if tool_name == "files":
        return classify_files(args)

    if tool_name == "excel":
        # Edits stay in memory until saved; saving/creating/overwriting a file on disk asks.
        from steadesk.orchestrator.excel import describe_file_change

        change = describe_file_change(args)
        if change:
            return Verdict("write", "Creates or changes a file on disk", key="excel:file", summary=change)
        return Verdict("read")

    # Desktop and browser actions are judged by what they hit (gui.py). App, memory,
    # web and done only open things, write in a confined folder, or read.
    return Verdict("read")


def _short_args(args: dict[str, Any], limit: int = 160) -> str:
    text = ", ".join(f"{k}={v!r}" for k, v in args.items())
    return text if len(text) <= limit else text[: limit - 1] + "…"
