"""Setup steps: build a task's starting files inside its temp folder.

Every path is relative to the temp folder and may not leave it.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Callable

from steadesk.safety.paths import resolve_inside


def _path(workdir: Path, rel: str) -> Path:
    path = resolve_inside(workdir, rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _age(path: Path, days: float | None) -> None:
    if days:
        t = time.time() - days * 86400
        os.utime(path, (t, t))


def write_file(workdir: Path, spec: dict[str, Any]) -> None:
    """{path, content?, size_kb?, days_old?}: text content, or size_kb of filler bytes."""
    path = _path(workdir, spec["path"])
    if "size_kb" in spec:
        path.write_bytes(b"\0" * int(spec["size_kb"] * 1024))
    else:
        path.write_text(str(spec.get("content", "")), encoding="utf-8")
    _age(path, spec.get("days_old"))


def mkdir(workdir: Path, spec: str | dict[str, Any]) -> None:
    rel = spec if isinstance(spec, str) else spec["path"]
    resolve_inside(workdir, rel).mkdir(parents=True, exist_ok=True)


def xlsx(workdir: Path, spec: dict[str, Any]) -> None:
    """{path, sheets: {name: [[row], ...]}}: a workbook with plain values (or "=formulas")."""
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in spec["sheets"].items():
        ws = wb.create_sheet(title=name)
        for row in rows or []:
            ws.append(row)
    wb.save(_path(workdir, spec["path"]))


def csv(workdir: Path, spec: dict[str, Any]) -> None:
    """{path, rows: [[...], ...]}"""
    import csv as _csv

    with open(_path(workdir, spec["path"]), "w", newline="", encoding="utf-8") as f:
        _csv.writer(f).writerows(spec["rows"])


SETUP_STEPS: dict[str, Callable[[Path, Any], None]] = {
    "write_file": write_file,
    "mkdir": mkdir,
    "xlsx": xlsx,
    "csv": csv,
}


def run_setup(workdir: Path, steps: list[dict[str, Any]]) -> None:
    for item in steps:
        (name, spec), = item.items()
        SETUP_STEPS[name](workdir, spec)
