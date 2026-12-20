"""OpenpyxlBackend — file-based Excel editing with openpyxl (macOS + Windows).

No Excel install needed. The workbook is loaded into memory, edited, and
written back to disk on `save`. Consequences the model must know about (they
are repeated in results where they matter):

* Formulas are stored, not calculated. Reads return the formula plus the value
  Excel last cached in the file (when there is one). Saved files are flagged
  "recalculate on open", so Excel computes everything when the user opens them.
* Edits are invisible to an Excel window that already has the file open; the
  user sees them after reopening the file.
* openpyxl silently drops charts, images, shapes, pivot tables, slicers, form
  controls and (without keep_vba) macros from files it loads. `save` therefore
  refuses to overwrite a file on disk that contains any of those parts; the
  model has to save to a new file name instead (save_as).
"""

from __future__ import annotations

import os
import re
import statistics
import tempfile
import zipfile
from copy import copy
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.chart import (
    AreaChart,
    BarChart,
    DoughnutChart,
    LineChart,
    PieChart,
    Reference,
    ScatterChart,
    Series,
)
from openpyxl.chart.legend import Legend
from openpyxl.formatting.formatting import ConditionalFormattingList
from openpyxl.formatting.rule import CellIsRule, FormulaRule, Rule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.styles.differential import DifferentialStyle
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import range_boundaries
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.formula import ArrayFormula
from openpyxl.worksheet.table import Table, TableStyleInfo

from .base import ExcelBackend, ExcelError
from .paths import resolve_path, same_file

OPEN_EXTENSIONS = {".xlsx", ".xlsm", ".xltx", ".xltm"}
VBA_EXTENSIONS = {".xlsm", ".xltm"}
MAX_CELLS = 200_000  # cap per operation so 'A:Z' style addresses can't hang the agent

FORMULA_NOTE = (
    "This file-based backend does not calculate formulas: 'formula_cells' gives each "
    "formula and 'cached_value', the result Excel last saved in the file (null when the "
    "file was never calculated by Excel or the cell changed since it was loaded). Excel "
    "recalculates everything when the file is opened."
)
NOT_LIVE_NOTE = (
    "Changes are made to the file on disk, not to an Excel window. If the user has this "
    "file open in Excel they will only see the changes after closing and reopening it."
)
LIVE_ONLY = (
    "It needs a running Excel application; this backend edits .xlsx files directly. "
    "Use action='file' operation='open' with the file path instead."
)
_PIVOT = (
    "PivotTables need Excel's own engine: openpyxl cannot create, change or refresh them. "
    "Build a summary with formulas instead (e.g. SUMIFS/COUNTIFS via range write), or use "
    "the live backend (STEADESK_EXCEL_BACKEND=xlwings, Windows with Excel installed)."
)

# Parts of an .xlsx/.xlsm package that openpyxl does not carry through a
# load + save round trip. Values are human labels for the error message.
_UNPRESERVED_PARTS: list[tuple[re.Pattern, str, bool]] = [
    # (pattern, label, kept_when_keep_vba)
    (re.compile(r"^xl/charts/"), "charts", False),
    (re.compile(r"^xl/chartsheets/"), "chart sheets", False),
    (re.compile(r"^xl/drawings/(?!vmlDrawing)[^/]+\.xml$"), "drawings (charts, images or shapes)", False),
    (re.compile(r"^xl/media/"), "images", False),
    (re.compile(r"^xl/pivotTables/"), "pivot tables", False),
    (re.compile(r"^xl/pivotCache/"), "pivot tables", False),
    (re.compile(r"^xl/slicers/|^xl/slicerCaches/"), "slicers", False),
    (re.compile(r"^xl/timelines/|^xl/timelineCaches/"), "timelines", False),
    (re.compile(r"^xl/model/"), "a data model (Power Pivot)", False),
    (re.compile(r"^xl/connections\.xml$|^xl/queryTables/"), "data connections / queries", False),
    (re.compile(r"^xl/embeddings/"), "embedded objects", False),
    (re.compile(r"^xl/threadedComments/"), "threaded comments", False),
    (re.compile(r"^xl/activeX/|^xl/ctrlProps/"), "form controls", True),
    (re.compile(r"^xl/vbaProject\.bin$|^xl/vbaProjectSignature"), "VBA macros", True),
]

_CHART_KINDS = {
    "column_clustered": ("bar", "col", "clustered"),
    "column": ("bar", "col", "clustered"),
    "column_stacked": ("bar", "col", "stacked"),
    "column_stacked_100": ("bar", "col", "percentStacked"),
    "bar_clustered": ("bar", "bar", "clustered"),
    "bar": ("bar", "bar", "clustered"),
    "bar_stacked": ("bar", "bar", "stacked"),
    "bar_stacked_100": ("bar", "bar", "percentStacked"),
    "line": ("line", None, "standard"),
    "line_markers": ("line", None, "standard"),
    "line_stacked": ("line", None, "stacked"),
    "pie": ("pie", None, None),
    "doughnut": ("doughnut", None, None),
    "scatter": ("scatter", None, None),
    "scatter_lines": ("scatter", None, None),
    "area": ("area", None, "standard"),
    "area_stacked": ("area", None, "stacked"),
}
_LEGEND_POS = {"bottom": "b", "top": "t", "left": "l", "right": "r", "corner": "tr"}
_CF_OPERATORS = {
    "between": "between", "not_between": "notBetween", "equal": "equal",
    "not_equal": "notEqual", "greater": "greaterThan", "less": "lessThan",
    "greater_equal": "greaterThanOrEqual", "less_equal": "lessThanOrEqual",
}
_CALC_MODES = {"automatic": "auto", "manual": "manual", "semiautomatic": "autoNoTable"}
_BORDER_STYLES = {"thin", "medium", "thick", "dashed", "dotted", "double", "hair", "none"}
_TABLE_NAME = re.compile(r"^[A-Za-z_\\][A-Za-z0-9_.\\]*$")


def scan_unpreserved_parts(path: str, keep_vba: bool = False) -> list[str]:
    """Labels of the parts in the workbook at `path` that openpyxl would drop on
    re-save (empty list if none, or if the file is not a zip package)."""
    try:
        if not zipfile.is_zipfile(path):
            return []
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
    except OSError:
        return []
    found: list[str] = []
    for name in names:
        for pattern, label, kept_with_vba in _UNPRESERVED_PARTS:
            if pattern.search(name) and not (keep_vba and kept_with_vba) and label not in found:
                found.append(label)
    return found


def _rgb(color) -> str:
    """[R, G, B] -> 'FFRRGGBB' (openpyxl aRGB)."""
    try:
        r, g, b = (int(c) for c in color)
    except (TypeError, ValueError):
        raise ExcelError(f"Colors are [R, G, B] lists of 0-255 integers, got {color!r}.") from None
    for c in (r, g, b):
        if not 0 <= c <= 255:
            raise ExcelError(f"Color components must be 0-255, got {color!r}.")
    return f"FF{r:02X}{g:02X}{b:02X}"


def _jsonable(value):
    if isinstance(value, ArrayFormula):
        return value.text
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _is_formula(value) -> bool:
    return isinstance(value, ArrayFormula) or (isinstance(value, str) and value.startswith("=") and len(value) > 1)


def _trim_trailing_empty(rows: list[list]) -> list[list]:
    while rows and all(v is None or v == "" for v in rows[-1]):
        rows.pop()
    return rows if rows else [[None]]


@dataclass
class _ChartEntry:
    name: str
    sheet: str           # sheet the chart sits on
    chart: Any
    chart_type: str
    source_sheet: str
    source_range: str
    anchor: str
    width_cm: float
    height_cm: float
    title: str | None = None
    legend: str | None = "r"        # None = hidden
    axis_titles: dict = field(default_factory=dict)


class OpenpyxlBackend(ExcelBackend):
    """Edits one workbook file at a time, in memory, until `save`."""

    name = "openpyxl"
    live = False
    unsupported_reasons = {
        "connect": LIVE_ONLY,
        "list_open_workbooks": LIVE_ONLY,
        "table_toggle_totals": (
            "openpyxl cannot generate a table totals row. Write a formula below the table "
            "instead, e.g. =SUBTOTAL(109,Table1[Amount])."
        ),
        "table_set_column_total": (
            "openpyxl cannot generate a table totals row. Write a formula below the table "
            "instead, e.g. =SUBTOTAL(109,Table1[Amount])."
        ),
        "table_filter": (
            "openpyxl can store filter settings but cannot evaluate them or hide rows, so the "
            "filter would not take effect. Read the data (table get_data) and filter it "
            "yourself, or use the live xlwings backend."
        ),
        "calc_calculate": (
            "openpyxl has no calculation engine. Formulas are calculated by Excel when the "
            "file is opened (saved files are flagged to recalculate on open)."
        ),
        "screenshot": (
            "There is no renderer in the file-based backend. Open the file in Excel and use "
            "the desktop screenshot instead."
        ),
        **{op: _PIVOT for op in (
            "pivot_list", "pivot_create_from_range", "pivot_create_from_table", "pivot_add_field",
            "pivot_remove_field", "pivot_list_fields", "pivot_refresh", "pivot_set_layout",
            "pivot_set_subtotals", "pivot_set_grand_totals", "pivot_sort_field",
            "pivot_filter_field", "pivot_delete", "pivot_set_field_number_format",
        )},
    }

    def __init__(self):
        self._reset()

    def _reset(self):
        archive = getattr(getattr(self, "_wb", None), "vba_archive", None)
        if archive is not None:  # keep_vba holds the source zip open
            try:
                archive.close()
            except Exception:
                pass
        self._wb: Workbook | None = None
        self._path: str | None = None          # file the workbook was loaded from / last saved to
        self._keep_vba = False
        self._unpreserved: list[str] = []      # parts the loaded file had that openpyxl dropped
        self._written: set[str] = set()        # paths this backend wrote from the current workbook
        self._dirty = False
        self._cache_wb: Workbook | None = None  # data_only copy for cached formula results
        self._cache_valid = False
        self._touched: set[tuple[str, str]] = set()
        self._charts: dict[str, _ChartEntry] = {}

    # ── internals ──────────────────────────────────────────────────────────

    @property
    def current_path(self) -> str | None:
        return self._path

    @property
    def wb(self) -> Workbook:
        if self._wb is None:
            raise ExcelError(
                "No workbook is open. Use action='file' with operation='open' (existing file) "
                "or operation='create' (new workbook) first."
            )
        return self._wb

    def _changed(self, structural: bool = False):
        self._dirty = True
        if structural:
            self._cache_valid = False

    def _sheet(self, sheet_name: str | None):
        wb = self.wb
        if not sheet_name:
            return wb.active
        if sheet_name in wb.sheetnames:
            return wb[sheet_name]
        for title in wb.sheetnames:
            if title.lower() == str(sheet_name).lower():
                return wb[title]
        raise ExcelError(f"Sheet '{sheet_name}' not found. Sheets: {wb.sheetnames}")

    def _bounds(self, ws, address: str, clip: bool = False) -> tuple[int, int, int, int]:
        """(min_col, min_row, max_col, max_row) for an A1 address. Whole-row/column
        addresses ('A:C', '2:5') are clipped to the used range; `clip` clips any range."""
        addr = str(address).strip()
        if "!" in addr:
            addr = addr.rsplit("!", 1)[1]
        addr = addr.replace("$", "").upper()
        try:
            min_col, min_row, max_col, max_row = range_boundaries(addr)
        except (ValueError, TypeError):
            raise ExcelError(f"Invalid cell/range address '{address}'. Use A1 notation, e.g. 'A1' or 'A1:D10'.") from None
        whole = min_row is None or max_row is None or min_col is None or max_col is None
        min_col = min_col or 1
        min_row = min_row or 1
        max_col = max_col or ws.max_column
        max_row = max_row or ws.max_row
        if clip or whole:
            max_col = max(min_col, min(max_col, ws.max_column))
            max_row = max(min_row, min(max_row, ws.max_row))
        if (max_col - min_col + 1) * (max_row - min_row + 1) > MAX_CELLS:
            raise ExcelError(
                f"Range '{address}' covers more than {MAX_CELLS:,} cells. Use a smaller range."
            )
        return min_col, min_row, max_col, max_row

    @staticmethod
    def _ref(min_col, min_row, max_col, max_row) -> str:
        a = f"{get_column_letter(min_col)}{min_row}"
        b = f"{get_column_letter(max_col)}{max_row}"
        return a if a == b else f"{a}:{b}"

    def _cached_value(self, sheet_title: str, coord: str):
        if (sheet_title, coord) in self._touched or not self._cache_valid:
            return None
        if self._cache_wb is None:
            if not self._path or not os.path.exists(self._path):
                return None
            try:
                self._cache_wb = load_workbook(self._path, data_only=True)
            except Exception:
                self._cache_valid = False
                return None
        try:
            return _jsonable(self._cache_wb[sheet_title][coord].value)
        except KeyError:
            return None

    @staticmethod
    def _check_extension(path: str) -> str:
        ext = os.path.splitext(path)[1].lower()
        if ext in OPEN_EXTENSIONS:
            return ext
        if ext == ".xls":
            raise ExcelError(
                "The old binary .xls format is not supported by openpyxl. Ask the user to save it "
                "as .xlsx in Excel, or use the live xlwings backend on Windows."
            )
        if ext in {".csv", ".tsv"}:
            raise ExcelError(f"{ext} is plain text, not a workbook: read or write it as a text file instead.")
        raise ExcelError(f"Unsupported file type '{ext or '(none)'}'. Use .xlsx (or .xlsm for macro workbooks).")

    @staticmethod
    def _lock_file_warning(path: str) -> str | None:
        folder, base = os.path.split(path)
        if os.path.exists(os.path.join(folder, "~$" + base)):
            return (
                "This file appears to be open in Excel right now (an Excel lock file exists). "
                "Excel will not show these edits, and saving over it may fail or be overwritten "
                "when the user saves in Excel; consider saving to a new file name."
            )
        return None

    def _info(self) -> dict:
        return {"file_path": self._path, "sheets": self.wb.sheetnames, "active_sheet": self.wb.active.title}

    # ── FILE / SESSION ─────────────────────────────────────────────────────

    def list_open_workbooks(self) -> list[dict]:
        if self._wb is None:
            return []
        return [{
            "name": os.path.basename(self._path) if self._path else "(new, unsaved workbook)",
            "full_path": self._path,
            "sheets": self._wb.sheetnames,
            "unsaved_changes": self._dirty,
            "backend": self.name,
        }]

    def test_file(self, file_path: str) -> dict:
        p = resolve_path(file_path)
        ext = os.path.splitext(p)[1].lower()
        exists = os.path.isfile(p)
        result = {
            "file_path": p,
            "exists": exists,
            "extension": ext,
            "is_valid": exists and ext in OPEN_EXTENSIONS and zipfile.is_zipfile(p),
            "size": os.path.getsize(p) if exists else 0,
        }
        if result["is_valid"]:
            parts = scan_unpreserved_parts(p, keep_vba=ext in VBA_EXTENSIONS)
            result["contains_unpreservable_parts"] = parts
            result["can_save_in_place"] = not parts
        return result

    def open(self, file_path: str) -> dict:
        p = resolve_path(file_path)
        if not os.path.isfile(p):
            raise ExcelError(f"File not found: {p}")
        ext = self._check_extension(p)
        keep_vba = ext in VBA_EXTENSIONS
        try:
            wb = load_workbook(p, keep_vba=keep_vba)
        except zipfile.BadZipFile:
            raise ExcelError(f"{p} is not a valid Excel workbook (it is not an .xlsx zip package).") from None
        except Exception as e:
            raise ExcelError(f"Could not open {p}: {e}") from e
        self._reset()
        self._wb, self._path, self._keep_vba = wb, p, keep_vba
        self._unpreserved = scan_unpreserved_parts(p, keep_vba=keep_vba)
        self._cache_valid = True
        result = {"success": True, **self._info(), "note": NOT_LIVE_NOTE}
        if self._unpreserved:
            result["warning"] = (
                f"This file contains {', '.join(self._unpreserved)}, which the file-based Excel "
                "backend cannot preserve. You can read and edit it, but it can only be saved "
                "under a NEW file name (action='file', operation='save', save_as='<new path>'); "
                "the original will not be overwritten."
            )
        lock = self._lock_file_warning(p)
        if lock:
            result["open_in_excel_warning"] = lock
        return result

    def create(self, file_path: str | None = None) -> dict:
        p = None
        if file_path:
            p = resolve_path(file_path)
            if os.path.splitext(p)[1].lower() != ".xlsx":
                raise ExcelError("New workbooks are created as .xlsx; give a file name ending in .xlsx.")
            if os.path.exists(p):
                raise ExcelError(
                    f"{p} already exists. Open it (operation='open') or choose another file name."
                )
            if not os.path.isdir(os.path.dirname(p)):
                raise ExcelError(f"Folder does not exist: {os.path.dirname(p)}")
        self._reset()
        self._wb = Workbook()
        if p:
            self._write(p)
        else:
            self._dirty = True
        result = {"success": True, **self._info()}
        if not p:
            result["note"] = "The workbook is only in memory until you save it with a file_path."
        return result

    def _write(self, target: str):
        """Atomically write the workbook to `target`."""
        wb = self.wb
        wb.calculation.fullCalcOnLoad = True  # Excel computes every formula on open
        folder = os.path.dirname(target)
        fd, tmp = tempfile.mkstemp(prefix=".steadesk-", suffix=os.path.splitext(target)[1], dir=folder)
        os.close(fd)
        try:
            wb.save(tmp)
            os.replace(tmp, target)
        except PermissionError as e:
            raise ExcelError(
                f"Could not write {target}: permission denied (is the file open in Excel?). "
                "Save to a different file name, or ask the user to close it."
            ) from e
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        self._path = target
        self._written.add(os.path.normcase(os.path.realpath(target)))
        self._dirty = False
        # The file now holds formulas without cached results.
        self._cache_wb = None
        self._cache_valid = False
        self._touched.clear()

    def save(self, file_path: str | None = None, save_as: str | None = None) -> dict:
        _ = self.wb  # raises if nothing is open
        requested = save_as or file_path
        target = resolve_path(requested) if requested else self._path
        if not target:
            raise ExcelError(
                "This workbook has never been saved. Call save with file_path='<path>.xlsx'."
            )
        ext = os.path.splitext(target)[1].lower()
        self._check_extension(target)
        if self._keep_vba and ext not in VBA_EXTENSIONS:
            raise ExcelError("This workbook contains macros; save it with a .xlsm extension.")
        if not self._keep_vba and ext in VBA_EXTENSIONS:
            raise ExcelError("This workbook has no macros; save it with a .xlsx extension.")
        if not os.path.isdir(os.path.dirname(target)):
            raise ExcelError(f"Folder does not exist: {os.path.dirname(target)}")

        if os.path.exists(target) and os.path.normcase(os.path.realpath(target)) not in self._written:
            parts = scan_unpreserved_parts(target, keep_vba=self._keep_vba)
            if same_file(target, self._path):
                parts = parts or self._unpreserved
            if parts:
                raise ExcelError(
                    f"Refusing to overwrite {target}: it contains {', '.join(parts)}, which the "
                    "file-based Excel backend (openpyxl) cannot preserve, so saving over it would "
                    "silently delete them. Save to a NEW file name instead: action='file', "
                    "operation='save', save_as='<new path>.xlsx' (e.g. add ' - edited' to the name)."
                )

        original = self._path
        self._write(target)
        result = {
            "success": True,
            "file_path": target,
            "note": "Formulas are saved uncalculated; Excel calculates them when the file is opened.",
        }
        if original and not same_file(original, target):
            result["original_untouched"] = original
        return result

    def close(self, save: bool = True) -> dict:
        if self._wb is None:
            return {"success": True, "note": "No workbook was open."}
        path = self._path
        if save and (self._dirty or not path):
            self.save()
            path = self._path
        discarded = (not save) and self._dirty
        self._reset()
        result = {"success": True, "file_path": path}
        if discarded:
            result["note"] = "Closed without saving; unsaved changes were discarded."
        return result

    def quit(self) -> dict:
        discarded = self._wb is not None and self._dirty
        self._reset()
        result = {"success": True}
        if discarded:
            result["note"] = "Closed without saving; unsaved changes were discarded."
        return result

    # ── SHEETS ─────────────────────────────────────────────────────────────

    def sheet_list(self) -> list[dict]:
        return [
            {
                "name": ws.title,
                "index": i,
                "visible": ws.sheet_state == "visible",
                "used_range": ws.dimensions,
            }
            for i, ws in enumerate(self.wb.worksheets, 1)
        ]

    def sheet_create(self, name: str, after: str | None = None, before: str | None = None) -> dict:
        if name in self.wb.sheetnames:
            raise ExcelError(f"A sheet named '{name}' already exists.")
        index = None
        if after:
            index = self.wb.index(self._sheet(after)) + 1
        elif before:
            index = self.wb.index(self._sheet(before))
        ws = self.wb.create_sheet(title=name, index=index)
        self._changed()
        return {"success": True, "name": ws.title}

    def sheet_rename(self, old_name: str, new_name: str) -> dict:
        ws = self._sheet(old_name)
        if new_name in self.wb.sheetnames:
            raise ExcelError(f"A sheet named '{new_name}' already exists.")
        ws.title = new_name
        self._changed(structural=True)
        return {
            "success": True,
            "name": new_name,
            "note": "Formulas on other sheets that refer to the old sheet name are not updated by this backend.",
        }

    def sheet_delete(self, name: str) -> dict:
        ws = self._sheet(name)
        visible = [s for s in self.wb.worksheets if s.sheet_state == "visible"]
        if len(self.wb.worksheets) == 1 or (ws.sheet_state == "visible" and len(visible) == 1):
            raise ExcelError("Cannot delete the only visible sheet of a workbook.")
        for key in [k for k, c in self._charts.items() if c.sheet == ws.title]:
            del self._charts[key]
        self.wb.remove(ws)
        if self.wb.active is None or self.wb.active.sheet_state != "visible":
            self.wb.active = self.wb.worksheets.index(
                next(s for s in self.wb.worksheets if s.sheet_state == "visible")
            )
        self._changed(structural=True)
        return {"success": True}

    def sheet_copy(self, source: str, new_name: str) -> dict:
        src = self._sheet(source)
        if new_name in self.wb.sheetnames:
            raise ExcelError(f"A sheet named '{new_name}' already exists.")
        copied = self.wb.copy_worksheet(src)
        copied.title = new_name
        self._changed()
        return {
            "success": True,
            "name": new_name,
            "note": "Copied values, styles, sizes and merged cells; tables, charts and images are not copied by this backend.",
        }

    def sheet_move(self, name: str, before: str | None = None, after: str | None = None) -> dict:
        ws = self._sheet(name)
        sheets = self.wb._sheets
        sheets.remove(ws)
        if before:
            sheets.insert(sheets.index(self._sheet(before)), ws)
        elif after:
            sheets.insert(sheets.index(self._sheet(after)) + 1, ws)
        else:
            sheets.append(ws)
        self._changed()
        return {"success": True, "order": self.wb.sheetnames}

    def sheet_visibility(self, name: str, visible: bool | None = None, very_hidden: bool = False) -> dict:
        ws = self._sheet(name)
        if visible is None:
            return {"name": ws.title, "visible": ws.sheet_state == "visible",
                    "very_hidden": ws.sheet_state == "veryHidden"}
        if visible:
            ws.sheet_state = "visible"
        else:
            others = [s for s in self.wb.worksheets if s is not ws and s.sheet_state == "visible"]
            if not others:
                raise ExcelError("Cannot hide the only visible sheet.")
            ws.sheet_state = "veryHidden" if very_hidden else "hidden"
            if self.wb.active is ws:
                self.wb.active = self.wb.worksheets.index(others[0])
        self._changed()
        return {"success": True}

    def sheet_tab_color(self, name: str, color: tuple[int, int, int] | None = None) -> dict:
        ws = self._sheet(name)
        if color is None:
            c = ws.sheet_properties.tabColor
            return {"name": ws.title, "color": getattr(c, "rgb", None) if c else None}
        ws.sheet_properties.tabColor = _rgb(color)
        self._changed()
        return {"success": True}

    # ── RANGES ─────────────────────────────────────────────────────────────

    def range_read(self, sheet_name: str, address: str) -> dict:
        ws = self._sheet(sheet_name)
        c1, r1, c2, r2 = self._bounds(ws, address, clip=True)
        rows, formula_cells = [], {}
        for row in ws.iter_rows(min_row=r1, max_row=r2, min_col=c1, max_col=c2):
            out = []
            for cell in row:
                value = cell.value
                if _is_formula(value):
                    formula = _jsonable(value)
                    formula_cells[cell.coordinate] = {
                        "formula": formula,
                        "cached_value": self._cached_value(ws.title, cell.coordinate),
                    }
                out.append(_jsonable(value))
            rows.append(out)
        rows = _trim_trailing_empty(rows)
        result = {
            "sheet": ws.title,
            "address": self._ref(c1, r1, c2, r1 + len(rows) - 1),
            "row_count": len(rows),
            "column_count": len(rows[0]) if rows else 0,
            "values": rows,
        }
        if formula_cells:
            result["formula_cells"] = formula_cells
            result["note"] = FORMULA_NOTE
        return result

    def range_write(self, sheet_name: str, address: str, values: list[list]) -> dict:
        ws = self._sheet(sheet_name)
        if not isinstance(values, list):
            values = [[values]]
        elif values and not any(isinstance(v, list) for v in values):
            values = [values]  # a flat list is one row
        c1, r1, _, _ = self._bounds(ws, address)
        width = max((len(r) if isinstance(r, list) else 1) for r in values) if values else 0
        if len(values) * max(width, 1) > MAX_CELLS:
            raise ExcelError(f"Too many cells in one write (max {MAX_CELLS:,}).")
        formulas = 0
        for i, row in enumerate(values):
            row = row if isinstance(row, list) else [row]
            for j, value in enumerate(row):
                cell = ws.cell(row=r1 + i, column=c1 + j)
                if isinstance(value, (dict, list)):
                    raise ExcelError(f"Cell values must be text, numbers, booleans or null, got {value!r}.")
                cell.value = value
                formulas += _is_formula(value)
                self._touched.add((ws.title, cell.coordinate))
        self._changed()
        last_row = r1 + max(len(values), 1) - 1
        result = {"success": True, "address": self._ref(c1, r1, c1 + max(width, 1) - 1, last_row)}
        if formulas:
            result["formulas_written"] = formulas
            result["note"] = "Formulas were written as formulas; they are calculated when the file is opened in Excel."
        return result

    def range_read_formulas(self, sheet_name: str, address: str) -> dict:
        ws = self._sheet(sheet_name)
        c1, r1, c2, r2 = self._bounds(ws, address, clip=True)
        rows = [[_jsonable(c.value) for c in row]
                for row in ws.iter_rows(min_row=r1, max_row=r2, min_col=c1, max_col=c2)]
        rows = _trim_trailing_empty(rows)
        return {"sheet": ws.title, "address": self._ref(c1, r1, c2, r1 + len(rows) - 1), "formulas": rows}

    def _cells(self, ws, address: str):
        c1, r1, c2, r2 = self._bounds(ws, address)
        return (c1, r1, c2, r2), ws.iter_rows(min_row=r1, max_row=r2, min_col=c1, max_col=c2)

    def range_clear(self, sheet_name: str, address: str, contents_only: bool = False) -> dict:
        ws = self._sheet(sheet_name)
        _, rows = self._cells(ws, address)
        for row in rows:
            for cell in row:
                if type(cell).__name__ == "MergedCell":
                    continue
                cell.value = None
                self._touched.add((ws.title, cell.coordinate))
                if not contents_only:
                    cell.font = Font()
                    cell.fill = PatternFill()
                    cell.border = Border()
                    cell.alignment = Alignment()
                    cell.number_format = "General"
                    cell.hyperlink = None
        self._changed()
        return {"success": True}

    def range_format(
        self,
        sheet_name: str,
        address: str,
        bold: bool | None = None,
        italic: bool | None = None,
        font_size: float | None = None,
        font_color: tuple[int, int, int] | None = None,
        bg_color: tuple[int, int, int] | None = None,
        number_format: str | None = None,
        h_align: str | None = None,
        v_align: str | None = None,
        wrap_text: bool | None = None,
        border: str | None = None,
        border_color: tuple[int, int, int] | None = None,
        column_width: float | None = None,
        row_height: float | None = None,
    ) -> dict:
        ws = self._sheet(sheet_name)
        (c1, r1, c2, r2), rows = self._cells(ws, address)
        font_changes = {k: v for k, v in {
            "bold": bold, "italic": italic, "size": font_size,
            "color": _rgb(font_color) if font_color is not None else None,
        }.items() if v is not None}
        align_changes = {k: v for k, v in {
            "horizontal": h_align, "vertical": v_align, "wrap_text": wrap_text,
        }.items() if v is not None}
        fill = PatternFill(fill_type="solid", start_color=_rgb(bg_color), end_color=_rgb(bg_color)) \
            if bg_color is not None else None
        side = None
        if border is not None:
            if border not in _BORDER_STYLES:
                raise ExcelError(f"border must be one of {sorted(_BORDER_STYLES)}.")
            side = Side() if border == "none" else Side(
                style=border, color=_rgb(border_color) if border_color is not None else "FF000000")
        count = 0
        for row in rows:
            for cell in row:
                if font_changes:
                    f = copy(cell.font)
                    for k, v in font_changes.items():
                        setattr(f, k, v)
                    cell.font = f
                if align_changes:
                    a = copy(cell.alignment)
                    for k, v in align_changes.items():
                        setattr(a, k, v)
                    cell.alignment = a
                if fill is not None:
                    cell.fill = fill
                if number_format is not None:
                    cell.number_format = number_format
                if side is not None:
                    cell.border = Border(left=side, right=side, top=side, bottom=side)
                count += 1
        if column_width is not None:
            for col in range(c1, c2 + 1):
                ws.column_dimensions[get_column_letter(col)].width = column_width
        if row_height is not None:
            for r in range(r1, r2 + 1):
                ws.row_dimensions[r].height = row_height
        self._changed()
        return {"success": True, "address": self._ref(c1, r1, c2, r2), "cells_formatted": count}

    def range_freeze_panes(self, sheet_name: str, address: str | None = None) -> dict:
        ws = self._sheet(sheet_name)
        cell = None
        if address and address.replace("$", "").upper() != "A1":
            c1, r1, _, _ = self._bounds(ws, address)
            cell = f"{get_column_letter(c1)}{r1}"
        ws.freeze_panes = cell
        self._changed()
        return {"success": True, "frozen_at": cell,
                "meaning": "rows above and columns left of this cell stay visible" if cell else "panes unfrozen"}

    def range_autofilter(self, sheet_name: str, address: str | None = None, show: bool = True) -> dict:
        ws = self._sheet(sheet_name)
        if show is False:
            ws.auto_filter.ref = None
            self._changed()
            return {"success": True, "autofilter": None}
        ref = self._ref(*self._bounds(ws, address)) if address else ws.dimensions
        c1, r1, c2, r2 = self._bounds(ws, ref)
        for t in ws.tables.values():
            tc1, tr1, tc2, tr2 = range_boundaries(t.ref)
            if not (c2 < tc1 or c1 > tc2 or r2 < tr1 or r1 > tr2):
                raise ExcelError(f"{ref} overlaps table '{t.displayName}', which already has its own filter buttons.")
        ws.auto_filter.ref = ref
        self._changed()
        return {"success": True, "autofilter": ref,
                "note": "Adds filter dropdowns to the header row; this backend cannot apply filter criteria or hide rows."}

    def range_merge(self, sheet_name: str, address: str) -> dict:
        ws = self._sheet(sheet_name)
        ref = self._ref(*self._bounds(ws, address))
        ws.merge_cells(ref)
        self._changed()
        return {"success": True, "address": ref}

    def range_unmerge(self, sheet_name: str, address: str) -> dict:
        ws = self._sheet(sheet_name)
        c1, r1, c2, r2 = self._bounds(ws, address)
        removed = []
        for mr in list(ws.merged_cells.ranges):
            if not (mr.max_col < c1 or mr.min_col > c2 or mr.max_row < r1 or mr.min_row > r2):
                ws.unmerge_cells(str(mr))
                removed.append(str(mr))
        if not removed:
            raise ExcelError(f"No merged cells in {address}.")
        self._changed()
        return {"success": True, "unmerged": removed}

    def range_autofit(self, sheet_name: str, address: str, columns: bool = True, rows: bool = True) -> dict:
        ws = self._sheet(sheet_name)
        c1, r1, c2, r2 = self._bounds(ws, address, clip=True)
        widths = {}
        if columns:
            for col in range(c1, c2 + 1):
                longest = 0
                for r in range(r1, r2 + 1):
                    v = ws.cell(row=r, column=col).value
                    if v is None:
                        continue
                    text = "0000000000" if _is_formula(v) else str(_jsonable(v))
                    longest = max(longest, max(len(line) for line in text.split("\n")))
                if longest:
                    letter = get_column_letter(col)
                    ws.column_dimensions[letter].width = min(longest + 2, 80)
                    widths[letter] = ws.column_dimensions[letter].width
            self._changed()
        result = {"success": True, "column_widths": widths,
                  "note": "Widths are estimated from character counts (this backend cannot measure rendered text)."}
        if rows:
            result["note"] += " Row heights are left for Excel to size automatically."
        return result

    def _sort_rows(self, ws, c1, r1, c2, r2, key_index: int, ascending: bool) -> int:
        """Sort rows r1..r2 (columns c1..c2) by column c1+key_index, moving values and styles."""
        grid = [[ws.cell(row=r, column=c) for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)]
        if any(_is_formula(cell.value) for row in grid for cell in row):
            raise ExcelError(
                "This range contains formulas. The file-based backend moves values but cannot rewrite "
                "formula references, so sorting would break them. Sort in Excel (live xlwings backend), "
                "or read the data, sort it yourself and write the sorted values back."
            )
        if any(type(cell).__name__ == "MergedCell" for row in grid for cell in row):
            raise ExcelError("Cannot sort a range that contains merged cells; unmerge them first.")
        if not 0 <= key_index < c2 - c1 + 1:
            raise ExcelError(f"key_column must be between 1 and {c2 - c1 + 1} for this range.")
        snapshot = [[(cell.value, copy(cell._style), cell.hyperlink) for cell in row] for row in grid]
        filled = [row for row in snapshot if row[key_index][0] is not None]
        empty = [row for row in snapshot if row[key_index][0] is None]

        def key(row):
            # Numbers, then dates, then text, then booleans (Excel's ascending order).
            v = row[key_index][0]
            if isinstance(v, bool):
                return (3, int(v), "")
            if isinstance(v, (int, float)):
                return (0, v, "")
            if isinstance(v, datetime):
                return (1, v.timestamp(), "")
            if isinstance(v, date):
                return (1, datetime.combine(v, time()).timestamp(), "")
            return (2, 0, str(v).lower())

        filled.sort(key=key, reverse=not ascending)
        for r_off, row in enumerate(filled + empty):
            for c_off, (value, style, link) in enumerate(row):
                cell = grid[r_off][c_off]
                cell.value = value
                cell._style = style
                cell.hyperlink = link
                self._touched.add((ws.title, cell.coordinate))
        self._changed(structural=True)
        return len(filled) + len(empty)

    def range_sort(self, sheet_name: str, address: str, key_column: int = 1,
                   ascending: bool = True, has_header: bool = True) -> dict:
        ws = self._sheet(sheet_name)
        c1, r1, c2, r2 = self._bounds(ws, address, clip=True)
        if has_header:
            r1 += 1
        if r1 > r2:
            return {"success": True, "rows_sorted": 0}
        n = self._sort_rows(ws, c1, r1, c2, r2, key_column - 1, ascending)
        return {"success": True, "rows_sorted": n}

    def _search_cells(self, ws, address: str | None):
        if address:
            _, rows = self._cells(ws, address)
        else:
            rows = ws.iter_rows()
        for row in rows:
            yield from row

    def range_find(self, sheet_name: str, search_text: str, address: str | None = None) -> dict | None:
        ws = self._sheet(sheet_name)
        needle = str(search_text).lower()
        matches = []
        for cell in self._search_cells(ws, address):
            if cell.value is not None and needle in str(_jsonable(cell.value)).lower():
                matches.append({"address": cell.coordinate, "value": _jsonable(cell.value)})
                if len(matches) >= 50:
                    break
        if not matches:
            return None
        return {**matches[0], "matches": matches, "match_count_capped_at_50": len(matches) >= 50}

    def range_replace(self, sheet_name: str, find_text: str, replace_text: str, address: str | None = None) -> dict:
        ws = self._sheet(sheet_name)
        pattern = re.compile(re.escape(str(find_text)), re.IGNORECASE)
        replaced = 0
        for cell in self._search_cells(ws, address):
            v = cell.value
            if isinstance(v, str) and not _is_formula(v) and pattern.search(v):
                cell.value = pattern.sub(lambda _m: str(replace_text), v)
                self._touched.add((ws.title, cell.coordinate))
                replaced += 1
        if replaced:
            self._changed()
        return {"success": replaced > 0, "cells_changed": replaced,
                "note": "Text cells only; formulas are not changed."}

    _SHIFT_NOTE = (
        "Cell values and styles were shifted, but this backend does NOT update formulas, tables, "
        "charts, merged cells, conditional formats or named ranges that refer to the moved cells. "
        "Check and rewrite any affected formulas."
    )

    def range_insert_rows(self, sheet_name: str, address: str, count: int = 1) -> dict:
        ws = self._sheet(sheet_name)
        _, r1, _, _ = self._bounds(ws, address)
        ws.insert_rows(r1, amount=count)
        self._changed(structural=True)
        return {"success": True, "inserted_at_row": r1, "count": count, "warning": self._SHIFT_NOTE}

    def range_delete_rows(self, sheet_name: str, address: str) -> dict:
        ws = self._sheet(sheet_name)
        _, r1, _, r2 = self._bounds(ws, address)
        ws.delete_rows(r1, amount=r2 - r1 + 1)
        self._changed(structural=True)
        return {"success": True, "deleted_rows": f"{r1}-{r2}", "warning": self._SHIFT_NOTE}

    def range_insert_columns(self, sheet_name: str, address: str, count: int = 1) -> dict:
        ws = self._sheet(sheet_name)
        c1, _, _, _ = self._bounds(ws, address)
        ws.insert_cols(c1, amount=count)
        self._changed(structural=True)
        return {"success": True, "inserted_at_column": get_column_letter(c1), "count": count,
                "warning": self._SHIFT_NOTE}

    def range_delete_columns(self, sheet_name: str, address: str) -> dict:
        ws = self._sheet(sheet_name)
        c1, _, c2, _ = self._bounds(ws, address)
        ws.delete_cols(c1, amount=c2 - c1 + 1)
        self._changed(structural=True)
        return {"success": True, "deleted_columns": f"{get_column_letter(c1)}-{get_column_letter(c2)}",
                "warning": self._SHIFT_NOTE}

    def range_used(self, sheet_name: str) -> dict:
        ws = self._sheet(sheet_name)
        c1, r1, c2, r2 = ws.min_column, ws.min_row, ws.max_column, ws.max_row
        return {
            "address": self._ref(c1, r1, c2, r2),
            "row_count": r2 - r1 + 1,
            "column_count": c2 - c1 + 1,
            "last_cell": f"{get_column_letter(c2)}{r2}",
        }

    def range_summary(self, sheet_name: str, address: str) -> dict:
        ws = self._sheet(sheet_name)
        (c1, r1, c2, r2), rows = self._cells(ws, address)
        nums, non_empty, uncalculated = [], 0, 0
        for row in rows:
            for cell in row:
                v = cell.value
                if v is None or v == "":
                    continue
                non_empty += 1
                if _is_formula(v):
                    v = self._cached_value(ws.title, cell.coordinate)
                    if v is None:
                        uncalculated += 1
                        continue
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    nums.append(v)
        result = {"address": self._ref(c1, r1, c2, r2), "count": non_empty, "numeric_count": len(nums)}
        if nums:
            result.update(sum=sum(nums), min=min(nums), max=max(nums),
                          average=round(statistics.fmean(nums), 2), median=statistics.median(nums))
        if uncalculated:
            result["formulas_without_cached_value"] = uncalculated
            result["note"] = "Some cells are formulas with no calculated value in the file; they were left out."
        return result

    def range_set_hyperlink(self, sheet_name: str, address: str, url: str, display_text: str | None = None) -> dict:
        ws = self._sheet(sheet_name)
        c1, r1, _, _ = self._bounds(ws, address)
        cell = ws.cell(row=r1, column=c1)
        cell.hyperlink = url
        if display_text is not None or cell.value is None:
            cell.value = display_text or url
        try:
            cell.style = "Hyperlink"
        except Exception:
            pass
        self._touched.add((ws.title, cell.coordinate))
        self._changed()
        return {"success": True, "address": cell.coordinate}

    def range_set_validation(self, sheet_name: str, address: str, validation_type: str = "list",
                             formula: str = "") -> dict:
        ws = self._sheet(sheet_name)
        ref = self._ref(*self._bounds(ws, address))
        kinds = {"list": "list", "whole": "whole", "decimal": "decimal", "date": "date",
                 "text_length": "textLength"}
        if validation_type not in kinds:
            raise ExcelError(f"validation_type must be one of {sorted(kinds)}.")
        formula = str(formula or "").strip()
        if not formula:
            raise ExcelError("formula is required: e.g. 'Yes,No' for a list, or '1,100' for a min,max range.")
        if validation_type == "list":
            looks_like_ref = formula.startswith("=") or re.fullmatch(r"\$?[A-Za-z]+\$?\d+:\$?[A-Za-z]+\$?\d+", formula)
            f1 = formula.lstrip("=") if looks_like_ref else '"' + formula.replace('"', "") + '"'
            dv = DataValidation(type="list", formula1=f1, allow_blank=True)
        else:
            parts = [p.strip() for p in formula.split(",") if p.strip()]
            if len(parts) >= 2:
                dv = DataValidation(type=kinds[validation_type], operator="between",
                                    formula1=parts[0], formula2=parts[1], allow_blank=True)
            else:
                dv = DataValidation(type=kinds[validation_type], operator="greaterThanOrEqual",
                                    formula1=parts[0], allow_blank=True)
        dv.add(ref)
        ws.add_data_validation(dv)
        self._changed()
        return {"success": True, "address": ref}

    # ── TABLES ─────────────────────────────────────────────────────────────

    def _find_table(self, table_name: str):
        for ws in self.wb.worksheets:
            for name, table in dict.items(ws.tables):
                if name.lower() == str(table_name).lower():
                    return ws, table
        names = [n for ws in self.wb.worksheets for n in ws.tables.keys()]
        raise ExcelError(f"Table '{table_name}' not found. Tables: {names}")

    @staticmethod
    def _table_shape(ws, table) -> dict:
        c1, r1, c2, r2 = range_boundaries(table.ref)
        headers = bool(table.headerRowCount if table.headerRowCount is not None else 1)
        totals = bool(table.totalsRowCount)
        if headers:
            cols = [str(ws.cell(row=r1, column=c).value) for c in range(c1, c2 + 1)]
        else:
            cols = [col.name for col in table.tableColumns] or [f"Column{i}" for i in range(1, c2 - c1 + 2)]
        body_r1 = r1 + (1 if headers else 0)
        body_r2 = r2 - (1 if totals else 0)
        return {"bounds": (c1, r1, c2, r2), "headers": headers, "totals": totals,
                "columns": cols, "body": (body_r1, body_r2)}

    def _table_info(self, ws, table) -> dict:
        shape = self._table_shape(ws, table)
        b1, b2 = shape["body"]
        return {
            "name": table.displayName,
            "sheet": ws.title,
            "range": table.ref,
            "has_headers": shape["headers"],
            "show_totals": shape["totals"],
            "row_count": max(0, b2 - b1 + 1),
            "column_count": len(shape["columns"]),
            "columns": shape["columns"],
            "style": table.tableStyleInfo.name if table.tableStyleInfo else "",
        }

    def table_list(self) -> list[dict]:
        return [self._table_info(ws, t) for ws in self.wb.worksheets for t in ws.tables.values()]

    def _check_table_name(self, name: str, exclude=None):
        if not name or not _TABLE_NAME.match(name) or re.fullmatch(r"[A-Za-z]{1,3}\d+", name) or name.upper() in {"R", "C"}:
            raise ExcelError(
                f"Invalid table name '{name}': use letters, digits and underscores, start with a "
                "letter or underscore, no spaces, and it must not look like a cell address."
            )
        for ws in self.wb.worksheets:
            for t in ws.tables.values():
                if t is not exclude and t.displayName.lower() == name.lower():
                    raise ExcelError(f"A table named '{name}' already exists.")

    def _expand_region(self, ws, c1, r1) -> tuple[int, int, int, int]:
        c2, r2 = c1, r1
        while ws.cell(row=r1, column=c2 + 1).value not in (None, ""):
            c2 += 1
        while ws.cell(row=r2 + 1, column=c1).value not in (None, ""):
            r2 += 1
        return c1, r1, c2, r2

    def _prepare_headers(self, ws, c1, r1, c2):
        seen = set()
        for c in range(c1, c2 + 1):
            cell = ws.cell(row=r1, column=c)
            if cell.value is None or cell.value == "":
                cell.value = f"Column{c - c1 + 1}"
            elif _is_formula(cell.value):
                raise ExcelError(f"Table header {cell.coordinate} is a formula; headers must be plain text.")
            elif not isinstance(cell.value, str):
                cell.value = str(_jsonable(cell.value))
            key = cell.value.lower()
            if key in seen:
                raise ExcelError(f"Duplicate table header '{cell.value}' in {cell.coordinate}; headers must be unique.")
            seen.add(key)

    def table_create(self, sheet_name: str, range_address: str, table_name: str,
                     has_headers: bool = True, style: str | None = None) -> dict:
        ws = self._sheet(sheet_name)
        self._check_table_name(table_name)
        c1, r1, c2, r2 = self._bounds(ws, range_address)
        if ":" not in range_address:
            c1, r1, c2, r2 = self._expand_region(ws, c1, r1)
        for t in ws.tables.values():
            tc1, tr1, tc2, tr2 = range_boundaries(t.ref)
            if not (c2 < tc1 or c1 > tc2 or r2 < tr1 or r1 > tr2):
                raise ExcelError(f"The range overlaps existing table '{t.displayName}' ({t.ref}).")
        if ws.auto_filter.ref:
            ws.auto_filter.ref = None  # a sheet autofilter and a table filter can't coexist on one range
        ref = self._ref(c1, r1, c2, max(r2, r1 + 1) if has_headers else r2)
        if has_headers:
            self._prepare_headers(ws, c1, r1, c2)
        table = Table(displayName=table_name, ref=ref,
                      headerRowCount=1 if has_headers else 0)
        table.tableStyleInfo = TableStyleInfo(name=style or "TableStyleMedium2", showRowStripes=True,
                                              showColumnStripes=False, showFirstColumn=False,
                                              showLastColumn=False)
        if not has_headers:
            table._initialise_columns()
        ws.add_table(table)
        self._changed()
        return {"success": True, "name": table_name, "range": ref}

    def table_read(self, table_name: str) -> dict:
        ws, table = self._find_table(table_name)
        return self._table_info(ws, table)

    def table_get_data(self, table_name: str, visible_only: bool = False) -> dict:
        ws, table = self._find_table(table_name)
        shape = self._table_shape(ws, table)
        c1, _, c2, _ = shape["bounds"]
        b1, b2 = shape["body"]
        data = [[_jsonable(c.value) for c in row]
                for row in ws.iter_rows(min_row=b1, max_row=b2, min_col=c1, max_col=c2)] if b2 >= b1 else []
        result = {"headers": shape["columns"], "data": data, "row_count": len(data)}
        if any(_is_formula(v) for row in data for v in row):
            result["note"] = "Formula cells are returned as formulas; this backend does not calculate them."
        if visible_only:
            result["visible_only_note"] = "This backend cannot evaluate filters; all rows are returned."
        return result

    def _resize_table(self, ws, table, ref: str):
        table.ref = ref
        table.tableColumns = []
        table.autoFilter = None
        if not table.headerRowCount:
            table._initialise_columns()  # no header cells to name columns from at save time

    def table_add_row(self, table_name: str, values: list | None = None) -> dict:
        ws, table = self._find_table(table_name)
        shape = self._table_shape(ws, table)
        if shape["totals"]:
            raise ExcelError("This table has a totals row; adding rows to it is not supported by this backend.")
        c1, r1, c2, r2 = shape["bounds"]
        new_row = r2 + 1
        if any(ws.cell(row=new_row, column=c).value not in (None, "") for c in range(c1, c2 + 1)):
            raise ExcelError(f"Row {new_row} below the table is not empty; cannot extend the table.")
        values = list(values or [])
        if len(values) > c2 - c1 + 1:
            raise ExcelError(f"Got {len(values)} values but the table has {c2 - c1 + 1} columns.")
        for i, c in enumerate(range(c1, c2 + 1)):
            cell = ws.cell(row=new_row, column=c)
            above = ws.cell(row=r2, column=c)
            if r2 > r1:
                cell._style = copy(above._style)
            if i < len(values):
                cell.value = values[i]
            self._touched.add((ws.title, cell.coordinate))
        self._resize_table(ws, table, self._ref(c1, r1, c2, new_row))
        self._changed()
        return {"success": True, "row": new_row, "range": table.ref}

    def table_add_column(self, table_name: str, column_name: str, position: int | None = None) -> dict:
        ws, table = self._find_table(table_name)
        shape = self._table_shape(ws, table)
        c1, r1, c2, r2 = shape["bounds"]
        if position is not None and position != len(shape["columns"]) + 1:
            raise ExcelError(
                "This backend can only add a column at the right edge of a table (omit position). "
                "To put it elsewhere, rewrite the table's data in the order you want."
            )
        if not shape["headers"]:
            raise ExcelError("Adding columns to a table without a header row is not supported by this backend.")
        if column_name.lower() in (c.lower() for c in shape["columns"]):
            raise ExcelError(f"The table already has a column named '{column_name}'.")
        new_col = c2 + 1
        if any(ws.cell(row=r, column=new_col).value not in (None, "") for r in range(r1, r2 + 1)):
            raise ExcelError(f"Column {get_column_letter(new_col)} next to the table is not empty.")
        ws.cell(row=r1, column=new_col).value = column_name
        for r in range(r1, r2 + 1):
            ws.cell(row=r, column=new_col)._style = copy(ws.cell(row=r, column=c2)._style)
        self._resize_table(ws, table, self._ref(c1, r1, new_col, r2))
        self._changed()
        return {"success": True, "column": column_name, "range": table.ref}

    def table_rename(self, table_name: str, new_name: str) -> dict:
        ws, table = self._find_table(table_name)
        self._check_table_name(new_name, exclude=table)
        del ws.tables[table.name]
        table.displayName = new_name
        table.name = new_name
        ws.tables[new_name] = table
        self._changed()
        return {"success": True, "name": new_name,
                "note": "Formulas using the old table name (structured references) are not updated by this backend."}

    def table_delete(self, table_name: str) -> dict:
        ws, table = self._find_table(table_name)
        del ws.tables[table.name]
        self._changed()
        return {"success": True, "note": "The table was removed; its cell values were kept."}

    def table_resize(self, table_name: str, new_range: str) -> dict:
        ws, table = self._find_table(table_name)
        c1, r1, c2, r2 = self._bounds(ws, new_range)
        oc1, or1, _, _ = range_boundaries(table.ref)
        if (c1, r1) != (oc1, or1):
            raise ExcelError(f"The new range must start at the table's top-left cell {get_column_letter(oc1)}{or1}.")
        if table.headerRowCount != 0:
            self._prepare_headers(ws, c1, r1, c2)
        self._resize_table(ws, table, self._ref(c1, r1, c2, r2))
        self._changed()
        return {"success": True, "range": table.ref}

    def table_sort(self, table_name: str, column_name: str, ascending: bool = True) -> dict:
        ws, table = self._find_table(table_name)
        shape = self._table_shape(ws, table)
        lowered = [c.lower() for c in shape["columns"]]
        if column_name.lower() not in lowered:
            raise ExcelError(f"Column '{column_name}' not in table. Columns: {shape['columns']}")
        c1, _, c2, _ = shape["bounds"]
        b1, b2 = shape["body"]
        n = self._sort_rows(ws, c1, b1, c2, b2, lowered.index(column_name.lower()), ascending) if b2 >= b1 else 0
        return {"success": True, "rows_sorted": n}

    def table_clear_filters(self, table_name: str) -> dict:
        ws, table = self._find_table(table_name)
        if table.autoFilter is not None:
            table.autoFilter.filterColumn = []
        b1, b2 = self._table_shape(ws, table)["body"]
        for r in range(b1, b2 + 1):
            if ws.row_dimensions[r].hidden:
                ws.row_dimensions[r].hidden = False
        self._changed()
        return {"success": True}

    def table_set_style(self, table_name: str, style: str) -> dict:
        _, table = self._find_table(table_name)
        if table.tableStyleInfo is None:
            table.tableStyleInfo = TableStyleInfo(name=style, showRowStripes=True)
        else:
            table.tableStyleInfo.name = style
        self._changed()
        return {"success": True, "style": style}

    # ── CHARTS ─────────────────────────────────────────────────────────────

    def _chart(self, chart_name: str) -> _ChartEntry:
        for name, entry in self._charts.items():
            if name.lower() == str(chart_name).lower():
                return entry
        raise ExcelError(
            f"Chart '{chart_name}' not found. Charts created in this session: {list(self._charts)} "
            "(this backend can only edit charts it created; charts already in a file are not editable)."
        )

    def _source(self, sheet_name: str | None, source_range: str):
        src = str(source_range)
        if "!" in src:
            sheet_part, src = src.rsplit("!", 1)
            sheet_name = sheet_part.strip("'")
        ws = self._sheet(sheet_name)
        c1, r1, c2, r2 = self._bounds(ws, src)
        return ws, (c1, r1, c2, r2)

    def _build_chart(self, entry: _ChartEntry):
        kind = _CHART_KINDS.get(entry.chart_type)
        if kind is None:
            raise ExcelError(f"Unsupported chart_type '{entry.chart_type}'. Supported: {sorted(_CHART_KINDS)}")
        family, direction, grouping = kind
        ws, (c1, r1, c2, r2) = self._source(entry.source_sheet, entry.source_range)
        first_row = [ws.cell(row=r1, column=c).value for c in range(c1, c2 + 1)]
        has_header = any(isinstance(v, str) and not _is_formula(v) for v in first_row[1 if c2 > c1 else 0:])
        first_col = [ws.cell(row=r, column=c1).value for r in range(r1 + (1 if has_header else 0), r2 + 1)]
        has_categories = c2 > c1 and any(isinstance(v, (str, datetime, date)) for v in first_col)
        if family == "scatter":
            has_categories = c2 > c1
        data_c1 = c1 + (1 if has_categories else 0)
        data_r1 = r1 + (1 if has_header else 0)
        if data_r1 > r2:
            raise ExcelError("The source range has no data rows below its header.")

        if family == "bar":
            chart = BarChart()
            chart.type = direction
            chart.grouping = grouping
            if grouping != "clustered":
                chart.overlap = 100
        elif family == "line":
            chart = LineChart()
            chart.grouping = grouping
        elif family == "area":
            chart = AreaChart()
            chart.grouping = grouping
        elif family == "pie":
            chart = PieChart()
        elif family == "doughnut":
            chart = DoughnutChart()
        else:
            chart = ScatterChart()
            chart.style = 13

        if family == "scatter":
            xref = Reference(ws, min_col=c1, min_row=data_r1, max_row=r2)
            for col in range(data_c1, c2 + 1):
                yref = Reference(ws, min_col=col, min_row=r1 if has_header else data_r1, max_row=r2)
                series = Series(yref, xref, title_from_data=has_header)
                if entry.chart_type == "scatter":
                    series.marker.symbol = "circle"
                    series.graphicalProperties.line.noFill = True
                chart.series.append(series)
        else:
            data = Reference(ws, min_col=data_c1, max_col=c2, min_row=r1 if has_header else data_r1, max_row=r2)
            chart.add_data(data, titles_from_data=has_header)
            if has_categories:
                chart.set_categories(Reference(ws, min_col=c1, min_row=data_r1, max_row=r2))
            if entry.chart_type == "line_markers":
                for s in chart.series:
                    s.marker.symbol = "circle"
        if not chart.series:
            raise ExcelError("The source range has no data columns to plot.")

        if family not in ("pie", "doughnut"):
            # openpyxl 3.1 marks axes deleted by default; Excel then hides the axis labels.
            chart.x_axis.delete = False
            chart.y_axis.delete = False
            for axis, title in entry.axis_titles.items():
                (chart.x_axis if axis == "x" else chart.y_axis).title = title
        if entry.title:
            chart.title = entry.title
        chart.legend = Legend(legendPos=entry.legend) if entry.legend else None
        chart.width, chart.height = entry.width_cm, entry.height_cm
        return chart

    def _place(self, entry: _ChartEntry, replace: Any = None):
        chart = self._build_chart(entry)
        ws = self._sheet(entry.sheet)
        if replace is not None and replace in ws._charts:
            ws._charts.remove(replace)
        ws.add_chart(chart, entry.anchor)
        entry.chart = chart
        self._changed()

    @staticmethod
    def _anchor_from_points(left: float | None, top: float | None) -> str:
        # Default column ~48pt wide, row 15pt high: good enough to place a chart.
        col = int((left or 0) // 48) + 1
        row = int((top or 0) // 15) + 1
        return f"{get_column_letter(col)}{row}"

    def chart_list(self) -> list[dict]:
        out = [{
            "name": e.name, "sheet": e.sheet, "chart_type": e.chart_type,
            "source": f"{e.source_sheet}!{e.source_range}", "anchor": e.anchor,
            "title": e.title, "editable": True,
        } for e in self._charts.values()]
        ours = {id(e.chart) for e in self._charts.values()}
        for ws in self.wb.worksheets:
            for i, chart in enumerate(ws._charts, 1):
                if id(chart) not in ours:
                    out.append({"name": f"{ws.title}:chart{i}", "sheet": ws.title,
                                "chart_type": type(chart).__name__, "editable": False,
                                "note": "Chart from the file; this backend cannot edit or preserve it."})
        return out

    def chart_create(self, sheet_name: str, source_range: str, chart_type: str = "column_clustered",
                     chart_name: str | None = None, left: float | None = None, top: float | None = None,
                     width: float = 400, height: float = 300, target_range: str | None = None) -> dict:
        src_ws, (c1, r1, c2, r2) = self._source(sheet_name, source_range)
        dest_ws = self._sheet(sheet_name)
        name = chart_name or f"Chart{len(self._charts) + 1}"
        if any(n.lower() == name.lower() for n in self._charts):
            raise ExcelError(f"A chart named '{name}' already exists.")
        if target_range:
            tc1, tr1, _, _ = self._bounds(dest_ws, target_range)
            anchor = f"{get_column_letter(tc1)}{tr1}"
        elif left is None and top is None:
            anchor = f"{get_column_letter(c2 + 2)}{r1}" if dest_ws is src_ws else "A1"
        else:
            anchor = self._anchor_from_points(left, top)
        entry = _ChartEntry(
            name=name, sheet=dest_ws.title, chart=None, chart_type=chart_type,
            source_sheet=src_ws.title, source_range=self._ref(c1, r1, c2, r2), anchor=anchor,
            width_cm=round(width * 0.0352778, 2), height_cm=round(height * 0.0352778, 2),
        )
        self._place(entry)
        self._charts[name] = entry
        return {"success": True, "name": name, "sheet": entry.sheet, "anchor": anchor,
                "source": f"{entry.source_sheet}!{entry.source_range}"}

    def chart_create_from_table(self, table_name: str, sheet_name: str | None = None, chart_type: str = "column_clustered",
                                chart_name: str | None = None, left: float | None = None,
                                top: float | None = None, width: float = 400, height: float = 300) -> dict:
        ws, table = self._find_table(table_name)
        shape = self._table_shape(ws, table)
        c1, r1, c2, _ = shape["bounds"]
        _, b2 = shape["body"]
        source = f"'{ws.title}'!{self._ref(c1, r1, c2, b2)}"
        dest = sheet_name or ws.title
        if left is None and top is None and self._sheet(dest) is ws:
            left = (c2 + 1) * 48
            top = (r1 - 1) * 15
        return self.chart_create(dest, source, chart_type, chart_name, left, top, width, height)

    def chart_set_title(self, chart_name: str, title: str) -> dict:
        entry = self._chart(chart_name)
        entry.title = title
        entry.chart.title = title
        self._changed()
        return {"success": True}

    def chart_set_type(self, chart_name: str, chart_type: str) -> dict:
        entry = self._chart(chart_name)
        if chart_type not in _CHART_KINDS:
            raise ExcelError(f"Unsupported chart_type '{chart_type}'. Supported: {sorted(_CHART_KINDS)}")
        old_type, entry.chart_type = entry.chart_type, chart_type
        try:
            self._place(entry, replace=entry.chart)
        except ExcelError:
            entry.chart_type = old_type
            raise
        return {"success": True, "chart_type": chart_type}

    def chart_set_source(self, chart_name: str, sheet_name: str, source_range: str) -> dict:
        entry = self._chart(chart_name)
        src_ws, bounds = self._source(sheet_name, source_range)
        entry.source_sheet, entry.source_range = src_ws.title, self._ref(*bounds)
        self._place(entry, replace=entry.chart)
        return {"success": True, "source": f"{entry.source_sheet}!{entry.source_range}"}

    def chart_move(self, chart_name: str, left: float | None = None, top: float | None = None,
                   width: float | None = None, height: float | None = None) -> dict:
        entry = self._chart(chart_name)
        if left is not None or top is not None:
            entry.anchor = self._anchor_from_points(left, top)
            entry.chart.anchor = entry.anchor
        if width is not None:
            entry.width_cm = round(width * 0.0352778, 2)
            entry.chart.width = entry.width_cm
        if height is not None:
            entry.height_cm = round(height * 0.0352778, 2)
            entry.chart.height = entry.height_cm
        self._changed()
        return {"success": True, "anchor": entry.anchor}

    def chart_delete(self, chart_name: str) -> dict:
        entry = self._chart(chart_name)
        ws = self._sheet(entry.sheet)
        if entry.chart in ws._charts:
            ws._charts.remove(entry.chart)
        del self._charts[entry.name]
        self._changed()
        return {"success": True}

    def chart_set_legend(self, chart_name: str, show: bool, position: str | None = None) -> dict:
        entry = self._chart(chart_name)
        entry.legend = _LEGEND_POS.get(position or "right", "r") if show else None
        entry.chart.legend = Legend(legendPos=entry.legend) if entry.legend else None
        self._changed()
        return {"success": True}

    def chart_set_axis_title(self, chart_name: str, axis: str, title: str) -> dict:
        entry = self._chart(chart_name)
        if _CHART_KINDS[entry.chart_type][0] in ("pie", "doughnut"):
            raise ExcelError("Pie and doughnut charts have no axes.")
        if axis not in ("x", "y"):
            raise ExcelError("axis must be 'x' or 'y'.")
        entry.axis_titles[axis] = title
        (entry.chart.x_axis if axis == "x" else entry.chart.y_axis).title = title
        self._changed()
        return {"success": True}

    # ── CALCULATION ────────────────────────────────────────────────────────

    def calc_get_mode(self) -> dict:
        mode = self.wb.calculation.calcMode or "auto"
        reverse = {v: k for k, v in _CALC_MODES.items()}
        return {"mode": reverse.get(mode, mode),
                "note": "This is the mode stored in the file; this backend itself never calculates."}

    def calc_set_mode(self, mode: str) -> dict:
        if mode not in _CALC_MODES:
            raise ExcelError(f"mode must be one of {sorted(_CALC_MODES)}.")
        self.wb.calculation.calcMode = _CALC_MODES[mode]
        self._changed()
        return {"success": True, "mode": mode}

    # ── NAMED RANGES ───────────────────────────────────────────────────────

    def named_range_list(self) -> list[dict]:
        out = [{"name": n, "refers_to": "=" + (d.attr_text or ""), "scope": "workbook"}
               for n, d in self.wb.defined_names.items()]
        for ws in self.wb.worksheets:
            out += [{"name": n, "refers_to": "=" + (d.attr_text or ""), "scope": ws.title}
                    for n, d in ws.defined_names.items()]
        return out

    def _names_holding(self, name: str):
        if name in self.wb.defined_names:
            return self.wb.defined_names
        for ws in self.wb.worksheets:
            if name in ws.defined_names:
                return ws.defined_names
        raise ExcelError(f"Named range '{name}' not found.")

    def named_range_create(self, name: str, refers_to: str, scope: str = "workbook",
                           sheet_name: str | None = None) -> dict:
        if not re.fullmatch(r"[A-Za-z_\\][A-Za-z0-9_.\\]*", name or "") or re.fullmatch(r"[A-Za-z]{1,3}\d+", name):
            raise ExcelError(f"Invalid name '{name}': letters/digits/underscores, not a cell address.")
        holder = self._sheet(sheet_name).defined_names if scope == "sheet" else self.wb.defined_names
        if name in holder:
            raise ExcelError(f"Named range '{name}' already exists; use operation='update'.")
        holder[name] = DefinedName(name, attr_text=str(refers_to).lstrip("="))
        self._changed()
        return {"success": True, "name": name}

    def named_range_delete(self, name: str) -> dict:
        del self._names_holding(name)[name]
        self._changed()
        return {"success": True}

    def named_range_update(self, name: str, refers_to: str) -> dict:
        self._names_holding(name)[name].attr_text = str(refers_to).lstrip("=")
        self._changed()
        return {"success": True}

    # ── CONDITIONAL FORMATTING ─────────────────────────────────────────────

    def cond_format_add_rule(self, sheet_name: str, address: str, rule_type: str, operator: str | None = None,
                             formula: str | None = None, value1: Any = None, value2: Any = None,
                             font_color: tuple[int, int, int] | None = None,
                             bg_color: tuple[int, int, int] | None = None) -> dict:
        ws = self._sheet(sheet_name)
        ref = self._ref(*self._bounds(ws, address))
        font = Font(color=_rgb(font_color)) if font_color is not None else None
        fill = PatternFill(bgColor=_rgb(bg_color), fill_type="solid") if bg_color is not None else None
        if font is None and fill is None:
            fill = PatternFill(bgColor="FFFFC7CE", fill_type="solid")
            font = Font(color="FF9C0006")
        dxf = DifferentialStyle(font=font, fill=fill)

        def fval(v):
            if v is None:
                return None
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return str(v)
            s = str(v)
            return s.lstrip("=") if s.startswith("=") else ('"' + s.replace('"', '""') + '"' if not re.fullmatch(r"-?\d+(\.\d+)?", s) else s)

        if rule_type == "cell_value":
            if operator not in _CF_OPERATORS:
                raise ExcelError(f"cell_value rules need operator, one of {sorted(_CF_OPERATORS)}.")
            values = [fval(value1)] + ([fval(value2)] if operator in ("between", "not_between") else [])
            if None in values:
                raise ExcelError("cell_value rules need value1 (and value2 for between/not_between).")
            rule = CellIsRule(operator=_CF_OPERATORS[operator], formula=values, font=font, fill=fill)
        elif rule_type == "formula":
            if not formula:
                raise ExcelError("formula rules need formula, e.g. '=$C2>100'.")
            rule = FormulaRule(formula=[str(formula).lstrip("=")], font=font, fill=fill)
        elif rule_type == "duplicate":
            rule = Rule(type="duplicateValues", dxf=dxf)
        elif rule_type == "unique":
            rule = Rule(type="uniqueValues", dxf=dxf)
        elif rule_type == "top10":
            rule = Rule(type="top10", rank=int(value1 or 10), dxf=dxf)
        elif rule_type == "above_average":
            rule = Rule(type="aboveAverage", dxf=dxf)
        else:
            raise ExcelError(f"Unknown rule_type '{rule_type}'.")
        ws.conditional_formatting.add(ref, rule)
        self._changed()
        return {"success": True, "address": ref}

    def cond_format_clear(self, sheet_name: str, address: str) -> dict:
        ws = self._sheet(sheet_name)
        c1, r1, c2, r2 = self._bounds(ws, address)
        kept, removed = ConditionalFormattingList(), 0
        for cf in ws.conditional_formatting:
            overlaps = False
            for part in str(cf.sqref).split():
                pc1, pr1, pc2, pr2 = range_boundaries(part)
                if not (pc2 < c1 or pc1 > c2 or pr2 < r1 or pr1 > r2):
                    overlaps = True
            if overlaps:
                removed += len(cf.rules)
                continue
            for rule in cf.rules:
                kept.add(str(cf.sqref), rule)
        ws.conditional_formatting = kept
        self._changed()
        return {"success": True, "rules_removed": removed,
                "note": "Rules overlapping the range were removed entirely (including parts outside it)."}
