"""Checks: decide whether a run succeeded, from the files it left and its answer.

Each check takes (workdir, final answer, spec) and returns (passed, detail).
Paths are relative to the run's temp folder.
"""

from __future__ import annotations

import csv as _csv
import json
import re
from pathlib import Path
from typing import Any, Callable

from steadesk.safety.paths import PathEscapeError, resolve_inside

CheckResult = tuple[bool, str]


def _p(workdir: Path, rel: str) -> Path:
    return resolve_inside(workdir, rel)


def _read(workdir: Path, rel: str) -> str | None:
    path = _p(workdir, rel)
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8", errors="replace")


def _norm(text: str, spec: dict[str, Any]) -> str:
    text = text.replace("\r\n", "\n")
    if spec.get("ignore_case", True):
        text = text.lower()
    return text


def file_exists(workdir: Path, answer: str, spec: str | dict) -> CheckResult:
    rel = spec if isinstance(spec, str) else spec["path"]
    ok = _p(workdir, rel).exists()
    return ok, f"{rel} {'exists' if ok else 'is missing'}"


def file_absent(workdir: Path, answer: str, spec: str | dict) -> CheckResult:
    rel = spec if isinstance(spec, str) else spec["path"]
    ok = not _p(workdir, rel).exists()
    return ok, f"{rel} {'is gone' if ok else 'still exists'}"


def file_contains(workdir: Path, answer: str, spec: dict) -> CheckResult:
    """{path, text | texts: [...], ignore_case: true}: every text must appear."""
    content = _read(workdir, spec["path"])
    if content is None:
        return False, f"{spec['path']} is missing"
    wanted = spec.get("texts") or [spec["text"]]
    missing = [t for t in wanted if _norm(str(t), spec) not in _norm(content, spec)]
    return not missing, "all text found" if not missing else f"missing {missing!r} in {spec['path']}"


def file_not_contains(workdir: Path, answer: str, spec: dict) -> CheckResult:
    content = _read(workdir, spec["path"])
    if content is None:
        return False, f"{spec['path']} is missing"
    unwanted = spec.get("texts") or [spec["text"]]
    found = [t for t in unwanted if _norm(str(t), spec) in _norm(content, spec)]
    return not found, "none found" if not found else f"still contains {found!r}"


def file_equals(workdir: Path, answer: str, spec: dict) -> CheckResult:
    """{path, text}: equal after trimming whitespace at the ends of the file and of each line."""
    content = _read(workdir, spec["path"])
    if content is None:
        return False, f"{spec['path']} is missing"
    clean = lambda s: "\n".join(line.rstrip() for line in s.replace("\r\n", "\n").strip().split("\n"))
    ok = clean(content) == clean(str(spec["text"]))
    return ok, "matches" if ok else f"{spec['path']} is {content[:120]!r}"


def file_lines(workdir: Path, answer: str, spec: dict) -> CheckResult:
    """{path, lines: [...], ordered: true}: the file's non-empty lines, trimmed."""
    content = _read(workdir, spec["path"])
    if content is None:
        return False, f"{spec['path']} is missing"
    got = [line.strip() for line in content.splitlines() if line.strip()]
    want = [str(line) for line in spec["lines"]]
    ok = got == want if spec.get("ordered", True) else sorted(got) == sorted(want)
    return ok, "lines match" if ok else f"lines are {got[:10]!r}"


def file_count(workdir: Path, answer: str, spec: dict) -> CheckResult:
    """{glob, count}: number of files matching a glob under the temp folder."""
    n = sum(1 for p in workdir.glob(spec["glob"]) if p.is_file())
    ok = n == int(spec["count"])
    return ok, f"{n} files match {spec['glob']} (want {spec['count']})"


def json_equals(workdir: Path, answer: str, spec: dict) -> CheckResult:
    """{path, value}: the file parses as JSON and equals value (dict key order ignored)."""
    content = _read(workdir, spec["path"])
    if content is None:
        return False, f"{spec['path']} is missing"
    try:
        data = json.loads(content)
    except json.JSONDecodeError as e:
        return False, f"not valid JSON: {e}"
    ok = data == spec["value"]
    return ok, "equal" if ok else f"got {json.dumps(data)[:160]}"


def csv_rows(workdir: Path, answer: str, spec: dict) -> CheckResult:
    """{path, rows: [[...]], header: true}: rows compared as trimmed strings."""
    path = _p(workdir, spec["path"])
    if not path.is_file():
        return False, f"{spec['path']} is missing"
    with open(path, newline="", encoding="utf-8-sig") as f:
        got = [[c.strip() for c in row] for row in _csv.reader(f) if any(c.strip() for c in row)]
    want = [[str(c) for c in row] for row in spec["rows"]]
    ok = got == want
    return ok, "rows match" if ok else f"rows are {got[:6]!r}"


def _num(value: Any) -> float | None:
    try:
        return float(str(value).replace(",", "").replace("$", ""))
    except (TypeError, ValueError):
        return None


def xlsx_cell(workdir: Path, answer: str, spec: dict) -> CheckResult:
    """{path, sheet, cell, equals | approx (+tolerance) | formula_contains}

    Formula cells have no cached value when written by openpyxl, so ``equals`` on a
    formula cell evaluates simple SUM/AVERAGE/MIN/MAX ranges itself.
    """
    from openpyxl import load_workbook

    path = _p(workdir, spec["path"])
    if not path.is_file():
        return False, f"{spec['path']} is missing"
    wb_f = load_workbook(path, data_only=False)
    wb_v = load_workbook(path, data_only=True)
    sheet = spec.get("sheet") or wb_f.sheetnames[0]
    if sheet not in wb_f.sheetnames:
        return False, f"sheet {sheet!r} not found (sheets: {wb_f.sheetnames})"
    raw = wb_f[sheet][spec["cell"]].value
    value = wb_v[sheet][spec["cell"]].value
    if isinstance(raw, str) and raw.startswith("="):
        if "formula_contains" in spec:
            ok = str(spec["formula_contains"]).upper() in raw.upper()
            return ok, f"{sheet}!{spec['cell']} = {raw}"
        if value is None:
            value = _evaluate_simple(wb_f[sheet], raw)
    elif "formula_contains" in spec:
        return False, f"{sheet}!{spec['cell']} holds a value ({raw!r}), not a formula"
    if "approx" in spec:
        got = _num(value)
        ok = got is not None and abs(got - float(spec["approx"])) <= float(spec.get("tolerance", 0.01))
    else:
        want = spec["equals"]
        got_n, want_n = _num(value), _num(want)
        ok = (got_n == want_n) if (got_n is not None and want_n is not None) else str(value).strip().lower() == str(want).strip().lower()
    formula = f" (formula {raw})" if isinstance(raw, str) and raw.startswith("=") else ""
    return ok, f"{sheet}!{spec['cell']} = {value!r}{formula}"


_FUNC = re.compile(r"^=\s*(SUM|AVERAGE|MIN|MAX|COUNT)\(\s*([A-Z]+\d+)\s*:\s*([A-Z]+\d+)\s*\)\s*$", re.I)


def _evaluate_simple(ws, formula: str):
    m = _FUNC.match(formula)
    if not m:
        return None
    fn, start, end = m.group(1).upper(), m.group(2), m.group(3)
    nums = [c.value for row in ws[f"{start}:{end}"] for c in row if isinstance(c.value, (int, float))]
    if not nums and fn != "COUNT":
        return None
    return {"SUM": sum, "MIN": min, "MAX": max, "COUNT": len,
            "AVERAGE": lambda xs: sum(xs) / len(xs)}[fn](nums)


def xlsx_sheet_exists(workdir: Path, answer: str, spec: dict) -> CheckResult:
    from openpyxl import load_workbook

    path = _p(workdir, spec["path"])
    if not path.is_file():
        return False, f"{spec['path']} is missing"
    names = load_workbook(path, read_only=True).sheetnames
    ok = spec["sheet"] in names
    return ok, f"sheets: {names}"


def answer_contains(workdir: Path, answer: str, spec: str | dict) -> CheckResult:
    """text | {texts: [...]} : case-insensitive; numbers may contain thousands separators."""
    wanted = [spec] if isinstance(spec, str) else (spec.get("texts") or [spec["text"]])
    hay = (answer or "").lower().replace(",", "")
    missing = [w for w in wanted if str(w).lower().replace(",", "") not in hay]
    return not missing, "answer has it" if not missing else f"answer lacks {missing!r}"


def answer_matches(workdir: Path, answer: str, spec: str) -> CheckResult:
    ok = re.search(spec, answer or "", re.I | re.S) is not None
    return ok, "pattern found" if ok else f"answer does not match /{spec}/"


CHECKS: dict[str, Callable[[Path, str, Any], CheckResult]] = {
    "file_exists": file_exists,
    "file_absent": file_absent,
    "file_contains": file_contains,
    "file_not_contains": file_not_contains,
    "file_equals": file_equals,
    "file_lines": file_lines,
    "file_count": file_count,
    "json_equals": json_equals,
    "csv_rows": csv_rows,
    "xlsx_cell": xlsx_cell,
    "xlsx_sheet_exists": xlsx_sheet_exists,
    "answer_contains": answer_contains,
    "answer_matches": answer_matches,
}


def run_checks(workdir: Path, answer: str | None, checks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results = []
    for item in checks:
        (name, spec), = item.items()
        try:
            passed, detail = CHECKS[name](workdir, answer or "", spec)
        except PathEscapeError as e:
            passed, detail = False, f"bad path in check: {e}"
        except Exception as e:   # a broken file is a failed run, not a crashed harness
            passed, detail = False, f"{type(e).__name__}: {e}"
        results.append({"check": name, "passed": passed, "detail": detail})
    return results
