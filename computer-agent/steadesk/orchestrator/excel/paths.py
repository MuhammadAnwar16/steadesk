"""Path handling shared by the Excel backends and the approval summary."""

from __future__ import annotations

import os
import re

# A Windows drive path (C:\x, C:/x) or UNC path (\\server\share) is absolute on
# every OS, so a model-supplied Windows path never gets glued onto a POSIX home.
_WINDOWS_ABS = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\)")


def resolve_path(path: str) -> str:
    """Expand `~` and make `path` absolute. Relative paths resolve against the
    user's home directory (not the process working directory), because the
    model talks about files the way the user does ("Desktop\\sales.xlsx")."""
    raw = os.path.expandvars(os.path.expanduser(str(path).strip().strip('"')))
    if _WINDOWS_ABS.match(raw):
        return raw if os.name != "nt" else os.path.normpath(raw)
    if not os.path.isabs(raw):
        raw = os.path.join(os.path.expanduser("~"), raw)
    return os.path.normpath(os.path.abspath(raw))


def same_file(a: str | None, b: str | None) -> bool:
    """True when two paths name the same file (case-insensitive where the OS is)."""
    if not a or not b:
        return False
    norm = lambda p: os.path.normcase(os.path.realpath(p))  # noqa: E731
    return norm(a) == norm(b)
