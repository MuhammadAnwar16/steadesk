"""Excel backends for the agent's `excel` tool (strategy pattern).

* ``openpyxl`` (default, every OS): edits workbook files on disk, no Excel needed.
* ``xlwings`` (opt-in, Windows + Excel): drives a live Excel window over COM.

Pick with the env var ``STEADESK_EXCEL_BACKEND`` = ``openpyxl`` | ``xlwings`` |
``auto`` (default). ``auto`` means openpyxl everywhere; xlwings is used only
when asked for explicitly, on Windows, with xlwings importable — otherwise we
fall back to openpyxl and log why. Nothing Windows-only is imported unless the
xlwings backend is actually selected.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import sys
from typing import Any

from .base import ExcelBackend, ExcelError, ExcelUnsupportedError
from .paths import resolve_path, same_file

logger = logging.getLogger(__name__)

ENV_VAR = "STEADESK_EXCEL_BACKEND"
_backend: ExcelBackend | None = None


def select_backend_name(requested: str | None = None) -> str:
    """Decide which backend to use ("openpyxl" or "xlwings") without creating it."""
    choice = (requested if requested is not None else os.environ.get(ENV_VAR, "auto")).strip().lower() or "auto"
    if choice in ("auto", "openpyxl"):
        return "openpyxl"
    if choice != "xlwings":
        logger.warning("%s=%r is not one of openpyxl|xlwings|auto; using openpyxl.", ENV_VAR, choice)
        return "openpyxl"
    if sys.platform != "win32":
        logger.warning("%s=xlwings needs Windows with Excel installed; using openpyxl (file-based).", ENV_VAR)
        return "openpyxl"
    if importlib.util.find_spec("xlwings") is None:
        logger.warning("%s=xlwings but xlwings is not installed; using openpyxl (file-based).", ENV_VAR)
        return "openpyxl"
    return "xlwings"


def create_excel_backend(name: str | None = None) -> ExcelBackend:
    """Build a new backend instance (see `select_backend_name`)."""
    chosen = select_backend_name(name)
    if chosen == "xlwings":
        try:
            from .xlwings_backend import XlwingsBackend  # lazy: COM/pywin32 only load here

            return XlwingsBackend(visible=True)
        except Exception as e:  # Excel not installed, COM failure, ...
            logger.warning("Could not start the xlwings Excel backend (%s); using openpyxl (file-based).", e)
    from .openpyxl_backend import OpenpyxlBackend

    return OpenpyxlBackend()


def get_excel_backend() -> ExcelBackend:
    """The process-wide backend the excel tool uses, created on first use."""
    global _backend
    if _backend is None:
        _backend = create_excel_backend()
    return _backend


def reset_excel_backend() -> None:
    """Forget the current backend (after 'quit', or when the env var changes in tests)."""
    global _backend
    _backend = None


def describe_file_change(args: dict[str, Any]) -> str | None:
    """One-line summary if this `excel` tool call would create, modify, overwrite
    or delete a file on disk, else None.

    `args` are the excel tool's call arguments (action, operation, file_path,
    save_as, save_on_close, path, ...). Pure: no I/O beyond os.path checks; it
    reads the already-open workbook's path from the current backend (if one
    exists) to name the file a plain `save`/`close` writes to.
    """
    if not isinstance(args, dict):
        return None
    action = args.get("action")
    op = args.get("operation")

    def current() -> str | None:
        return _backend.current_path if _backend is not None else None

    if action == "file":
        if op == "create":
            path = args.get("file_path")
            if not path:
                return None  # in memory only until saved
            p = resolve_path(path)
            if os.path.exists(p):
                return f"Overwrite {p} with a new empty workbook"
            return f"Create new workbook {p}"
        if op == "save":
            target = args.get("save_as") or args.get("file_path")
            cur = current()
            if target:
                p = resolve_path(target)
                if same_file(p, cur):
                    return f"Save changes to {p}"
                if os.path.exists(p):
                    return f"Overwrite {p} with the open workbook"
                return f"Save the open workbook as new file {p}"
            return f"Save changes to {cur}" if cur else "Save changes to the open workbook"
        if op == "close":
            if args.get("save_on_close") is False:
                return None
            cur = current()
            return f"Save changes to {cur} and close it" if cur else "Save the open workbook and close it"
        return None
    if action == "screenshot" and args.get("path"):
        return f"Write a screenshot image to {resolve_path(args['path'])}"
    return None


__all__ = [
    "ENV_VAR",
    "ExcelBackend",
    "ExcelError",
    "ExcelUnsupportedError",
    "create_excel_backend",
    "describe_file_change",
    "get_excel_backend",
    "reset_excel_backend",
    "resolve_path",
    "select_backend_name",
]
