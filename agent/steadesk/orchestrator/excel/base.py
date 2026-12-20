"""The Excel backend interface shared by the file-based and live-Excel backends.

`ExcelBackend` lists every operation the agent-facing `excel` tool can call.
A backend overrides what it supports; anything else falls through to
`_unsupported()`, which raises `ExcelUnsupportedError` naming the backend and
the reason, so the model gets a clear error instead of a crash.

Method names and return shapes follow the original xlwings controller: every
method returns a JSON-serialisable dict/list (or None for "not found").
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class ExcelError(Exception):
    """Raised when an Excel operation fails. The message is shown to the model."""


class ExcelUnsupportedError(ExcelError):
    """Raised when the selected backend cannot do an operation at all."""


class ExcelBackend(ABC):
    """One open workbook at a time, plus the operations on it."""

    #: Short backend id: "openpyxl" or "xlwings".
    name: str = "base"
    #: True when edits happen in a running Excel window the user can watch;
    #: False when the backend edits the file on disk.
    live: bool = False
    #: Per-operation explanations used by `_unsupported()` (method name -> reason).
    unsupported_reasons: dict[str, str] = {}

    @property
    def current_path(self) -> str | None:
        """Absolute path of the open workbook, or None (nothing open / never saved)."""
        return None

    def _unsupported(self, operation: str):
        reason = self.unsupported_reasons.get(operation, "")
        message = f"'{operation}' is not supported by the {self.name} Excel backend."
        if reason:
            message += f" {reason}"
        raise ExcelUnsupportedError(message)


    # ── FILE / SESSION ──────────────────────────────────────────────

    def list_open_workbooks(self) -> list[dict]:
        """List all workbooks currently open across all Excel instances."""
        return self._unsupported("list_open_workbooks")

    def connect(self, name_or_path: str) -> dict:
        """Attach to a workbook already open in the Excel app, by name or full path."""
        return self._unsupported("connect")

    def test_file(self, file_path: str) -> dict:
        """Validate a file before opening."""
        return self._unsupported("test_file")

    @abstractmethod
    def open(self, file_path: str) -> dict:
        """Open an existing workbook file."""

    @abstractmethod
    def create(self, file_path: str | None=None) -> dict:
        """Create a new workbook, optionally saving to file_path."""

    @abstractmethod
    def save(self, file_path: str | None=None, save_as: str | None=None) -> dict:
        """Save the current workbook (to save_as/file_path when given: Save As)."""

    @abstractmethod
    def close(self, save: bool = True) -> dict:
        """Close the current workbook."""

    @abstractmethod
    def quit(self) -> dict:
        """Close the workbook without saving and release the backend (never quits a user's own Excel)."""


    # ── SHEETS ──────────────────────────────────────────────────────

    @abstractmethod
    def sheet_list(self) -> list[dict]:
        """List all worksheets."""

    def sheet_create(self, name: str, after: str | None=None, before: str | None=None) -> dict:
        """Add a new worksheet."""
        return self._unsupported("sheet_create")

    def sheet_rename(self, old_name: str, new_name: str) -> dict:
        """Rename a worksheet."""
        return self._unsupported("sheet_rename")

    def sheet_delete(self, name: str) -> dict:
        """Delete a worksheet."""
        return self._unsupported("sheet_delete")

    def sheet_copy(self, source: str, new_name: str) -> dict:
        """Copy a worksheet within the same workbook."""
        return self._unsupported("sheet_copy")

    def sheet_move(self, name: str, before: str | None=None, after: str | None=None) -> dict:
        """Move a worksheet to a new position."""
        return self._unsupported("sheet_move")

    def sheet_visibility(self, name: str, visible: bool | None=None, very_hidden: bool=False) -> dict:
        """Get or set sheet visibility."""
        return self._unsupported("sheet_visibility")

    def sheet_tab_color(self, name: str, color: tuple[int, int, int] | None=None) -> dict:
        """Get or set sheet tab color as (R, G, B)."""
        return self._unsupported("sheet_tab_color")


    # ── RANGES ──────────────────────────────────────────────────────

    @abstractmethod
    def range_read(self, sheet_name: str, address: str) -> dict:
        """Read values from a range."""

    @abstractmethod
    def range_write(self, sheet_name: str, address: str, values: list[list]) -> dict:
        """Write values to a range. Formulas are auto-detected (strings starting with '=')."""

    def range_read_formulas(self, sheet_name: str, address: str) -> dict:
        """Read formulas from a range."""
        return self._unsupported("range_read_formulas")

    def range_clear(self, sheet_name: str, address: str, contents_only: bool=False) -> dict:
        """Clear a range (contents only or everything including formatting)."""
        return self._unsupported("range_clear")

    def range_format(self, sheet_name: str, address: str, bold: bool | None=None, italic: bool | None=None, font_size: float | None=None, font_color: tuple[int, int, int] | None=None, bg_color: tuple[int, int, int] | None=None, number_format: str | None=None, h_align: str | None=None, v_align: str | None=None, wrap_text: bool | None=None, border: str | None=None, border_color: tuple[int, int, int] | None=None, column_width: float | None=None, row_height: float | None=None) -> dict:
        """Apply formatting to a range."""
        return self._unsupported("range_format")

    def range_freeze_panes(self, sheet_name: str, address: str | None=None) -> dict:
        """Freeze rows above and columns left of `address`; no address (or A1) unfreezes."""
        return self._unsupported("range_freeze_panes")

    def range_autofilter(self, sheet_name: str, address: str | None=None, show: bool=True) -> dict:
        """Add filter dropdowns to a range (show=False removes the sheet's autofilter)."""
        return self._unsupported("range_autofilter")

    def range_merge(self, sheet_name: str, address: str) -> dict:
        """Merge cells in range."""
        return self._unsupported("range_merge")

    def range_unmerge(self, sheet_name: str, address: str) -> dict:
        """Unmerge cells in range."""
        return self._unsupported("range_unmerge")

    def range_autofit(self, sheet_name: str, address: str, columns: bool=True, rows: bool=True) -> dict:
        """Autofit columns and/or rows for a range."""
        return self._unsupported("range_autofit")

    def range_sort(self, sheet_name: str, address: str, key_column: int=1, ascending: bool=True, has_header: bool=True) -> dict:
        """Sort a range by a column."""
        return self._unsupported("range_sort")

    def range_find(self, sheet_name: str, search_text: str, address: str | None=None) -> dict | None:
        """Find first cell containing search_text. Returns None if not found."""
        return self._unsupported("range_find")

    def range_replace(self, sheet_name: str, find_text: str, replace_text: str, address: str | None=None) -> dict:
        """Find and replace text in a range or entire sheet."""
        return self._unsupported("range_replace")

    def range_insert_rows(self, sheet_name: str, address: str, count: int=1) -> dict:
        """Insert rows above the specified range."""
        return self._unsupported("range_insert_rows")

    def range_delete_rows(self, sheet_name: str, address: str) -> dict:
        """Delete the rows covered by the range."""
        return self._unsupported("range_delete_rows")

    def range_insert_columns(self, sheet_name: str, address: str, count: int=1) -> dict:
        """Insert columns to the left of the specified range."""
        return self._unsupported("range_insert_columns")

    def range_delete_columns(self, sheet_name: str, address: str) -> dict:
        """Delete the columns covered by the range."""
        return self._unsupported("range_delete_columns")

    def range_used(self, sheet_name: str) -> dict:
        """Get the used range address of a sheet."""
        return self._unsupported("range_used")

    def range_summary(self, sheet_name: str, address: str) -> dict:
        """Get statistical summary of a numeric range without returning all values."""
        return self._unsupported("range_summary")

    def range_set_hyperlink(self, sheet_name: str, address: str, url: str, display_text: str | None=None) -> dict:
        """Add a hyperlink to a cell."""
        return self._unsupported("range_set_hyperlink")

    def range_set_validation(self, sheet_name: str, address: str, validation_type: str='list', formula: str='') -> dict:
        """Set data validation on a range. type='list' with formula='A,B,C'."""
        return self._unsupported("range_set_validation")


    # ── TABLES ──────────────────────────────────────────────────────

    def table_list(self) -> list[dict]:
        """List all tables in the workbook."""
        return self._unsupported("table_list")

    def table_create(self, sheet_name: str, range_address: str, table_name: str, has_headers: bool=True, style: str | None=None) -> dict:
        """Create a table from a range."""
        return self._unsupported("table_create")

    def table_read(self, table_name: str) -> dict:
        """Get table metadata."""
        return self._unsupported("table_read")

    def table_get_data(self, table_name: str, visible_only: bool=False) -> dict:
        """Get all data from a table as a 2D list."""
        return self._unsupported("table_get_data")

    def table_add_row(self, table_name: str, values: list | None=None) -> dict:
        """Append a row to a table."""
        return self._unsupported("table_add_row")

    def table_add_column(self, table_name: str, column_name: str, position: int | None=None) -> dict:
        """Add a column to a table."""
        return self._unsupported("table_add_column")

    def table_rename(self, table_name: str, new_name: str) -> dict:
        """Rename a table."""
        return self._unsupported("table_rename")

    def table_delete(self, table_name: str) -> dict:
        """Convert table back to range (unlist), effectively deleting the table structure."""
        return self._unsupported("table_delete")

    def table_resize(self, table_name: str, new_range: str) -> dict:
        """Resize a table to a new range."""
        return self._unsupported("table_resize")

    def table_toggle_totals(self, table_name: str, show: bool) -> dict:
        """Show or hide the totals row."""
        return self._unsupported("table_toggle_totals")

    def table_set_column_total(self, table_name: str, column_name: str, function: str='sum') -> dict:
        """Set a totals row function for a column. Functions: sum, count, average, max, min, none."""
        return self._unsupported("table_set_column_total")

    def table_sort(self, table_name: str, column_name: str, ascending: bool=True) -> dict:
        """Sort a table by column."""
        return self._unsupported("table_sort")

    def table_filter(self, table_name: str, column_name: str, criteria: str) -> dict:
        """Apply an AutoFilter to a table column."""
        return self._unsupported("table_filter")

    def table_clear_filters(self, table_name: str) -> dict:
        """Clear all filters from a table."""
        return self._unsupported("table_clear_filters")

    def table_set_style(self, table_name: str, style: str) -> dict:
        """Set table style (e.g. 'TableStyleMedium2')."""
        return self._unsupported("table_set_style")


    # ── CHARTS ──────────────────────────────────────────────────────

    def chart_list(self) -> list[dict]:
        """List all charts in the workbook."""
        return self._unsupported("chart_list")

    def chart_create(self, sheet_name: str, source_range: str, chart_type: str='column_clustered', chart_name: str | None=None, left: float=0, top: float=0, width: float=400, height: float=300, target_range: str | None=None) -> dict:
        """Create a chart from a range."""
        return self._unsupported("chart_create")

    def chart_create_from_table(self, table_name: str, sheet_name: str, chart_type: str='column_clustered', chart_name: str | None=None, left: float=0, top: float=0, width: float=400, height: float=300) -> dict:
        """Create a chart from a table's data."""
        return self._unsupported("chart_create_from_table")

    def chart_set_title(self, chart_name: str, title: str) -> dict:
        """Set or update a chart's title."""
        return self._unsupported("chart_set_title")

    def chart_set_type(self, chart_name: str, chart_type: str) -> dict:
        """Change a chart's type."""
        return self._unsupported("chart_set_type")

    def chart_set_source(self, chart_name: str, sheet_name: str, source_range: str) -> dict:
        """Change a chart's data source."""
        return self._unsupported("chart_set_source")

    def chart_move(self, chart_name: str, left: float | None=None, top: float | None=None, width: float | None=None, height: float | None=None) -> dict:
        """Move or resize a chart."""
        return self._unsupported("chart_move")

    def chart_delete(self, chart_name: str) -> dict:
        """Delete a chart."""
        return self._unsupported("chart_delete")

    def chart_set_legend(self, chart_name: str, show: bool, position: str | None=None) -> dict:
        """Show/hide chart legend. Position: bottom, top, left, right, corner."""
        return self._unsupported("chart_set_legend")

    def chart_set_axis_title(self, chart_name: str, axis: str, title: str) -> dict:
        """Set axis title. axis='x' (category) or 'y' (value)."""
        return self._unsupported("chart_set_axis_title")


    # ── PIVOT TABLES ────────────────────────────────────────────────

    def pivot_list(self) -> list[dict]:
        """List all PivotTables."""
        return self._unsupported("pivot_list")

    def pivot_create_from_range(self, source_sheet: str, source_range: str, dest_sheet: str, dest_cell: str, pivot_name: str) -> dict:
        """Create a PivotTable from a worksheet range."""
        return self._unsupported("pivot_create_from_range")

    def pivot_create_from_table(self, table_name: str, dest_sheet: str, dest_cell: str, pivot_name: str) -> dict:
        """Create a PivotTable from an Excel Table."""
        return self._unsupported("pivot_create_from_table")

    def pivot_add_field(self, pivot_name: str, field_name: str, area: str, position: int | None=None, function: str='sum', custom_name: str | None=None, number_format: str | None=None) -> dict:
        """Add a field to a PivotTable area."""
        return self._unsupported("pivot_add_field")

    def pivot_remove_field(self, pivot_name: str, field_name: str) -> dict:
        """Remove a field from PivotTable (set orientation to hidden=0)."""
        return self._unsupported("pivot_remove_field")

    def pivot_list_fields(self, pivot_name: str) -> dict:
        """List all fields and their current area assignment."""
        return self._unsupported("pivot_list_fields")

    def pivot_refresh(self, pivot_name: str) -> dict:
        """Refresh a PivotTable."""
        return self._unsupported("pivot_refresh")

    def pivot_set_layout(self, pivot_name: str, layout: str='tabular') -> dict:
        """Set PivotTable layout: 'compact', 'tabular', 'outline'."""
        return self._unsupported("pivot_set_layout")

    def pivot_set_subtotals(self, pivot_name: str, field_name: str, show: bool) -> dict:
        """Show or hide subtotals for a row/column field."""
        return self._unsupported("pivot_set_subtotals")

    def pivot_set_grand_totals(self, pivot_name: str, rows: bool | None=None, columns: bool | None=None) -> dict:
        """Show/hide grand totals for rows and/or columns."""
        return self._unsupported("pivot_set_grand_totals")

    def pivot_sort_field(self, pivot_name: str, field_name: str, ascending: bool=True) -> dict:
        """Sort a PivotTable field."""
        return self._unsupported("pivot_sort_field")

    def pivot_filter_field(self, pivot_name: str, field_name: str, values: list[str]) -> dict:
        """Filter a PivotTable field to show only specific values."""
        return self._unsupported("pivot_filter_field")

    def pivot_delete(self, pivot_name: str) -> dict:
        """Delete a PivotTable by clearing its range."""
        return self._unsupported("pivot_delete")

    def pivot_set_field_number_format(self, pivot_name: str, field_name: str, number_format: str) -> dict:
        """Set number format for a value field (e.g. '#,##0.00', '0%')."""
        return self._unsupported("pivot_set_field_number_format")


    # ── CALCULATION ─────────────────────────────────────────────────

    def calc_get_mode(self) -> dict:
        """Get the current calculation mode."""
        return self._unsupported("calc_get_mode")

    def calc_set_mode(self, mode: str) -> dict:
        """Set calculation mode: 'automatic', 'manual', 'semiautomatic'."""
        return self._unsupported("calc_set_mode")

    def calc_calculate(self, scope: str='workbook', sheet_name: str | None=None) -> dict:
        """Force recalculation. scope: 'workbook', 'sheet', 'app'."""
        return self._unsupported("calc_calculate")


    # ── NAMED RANGES ────────────────────────────────────────────────

    def named_range_list(self) -> list[dict]:
        """List all named ranges in the workbook."""
        return self._unsupported("named_range_list")

    def named_range_create(self, name: str, refers_to: str, scope: str='workbook', sheet_name: str | None=None) -> dict:
        """Create a named range. refers_to should be like '=Sheet1!$A$1:$B$10'."""
        return self._unsupported("named_range_create")

    def named_range_delete(self, name: str) -> dict:
        """Delete a named range."""
        return self._unsupported("named_range_delete")

    def named_range_update(self, name: str, refers_to: str) -> dict:
        """Update a named range's reference."""
        return self._unsupported("named_range_update")


    # ── CONDITIONAL FORMATTING ──────────────────────────────────────

    def cond_format_add_rule(self, sheet_name: str, address: str, rule_type: str, operator: str | None=None, formula: str | None=None, value1: Any=None, value2: Any=None, font_color: tuple[int, int, int] | None=None, bg_color: tuple[int, int, int] | None=None) -> dict:
        """Add a conditional formatting rule."""
        return self._unsupported("cond_format_add_rule")

    def cond_format_clear(self, sheet_name: str, address: str) -> dict:
        """Clear all conditional formatting from a range."""
        return self._unsupported("cond_format_clear")


    # ── SCREENSHOT ──────────────────────────────────────────────────

    def screenshot(self, sheet_name: str | None=None, range_address: str | None=None, path: str | None=None) -> dict:
        """Take a screenshot of the workbook, a sheet, or a range. Saves as PNG."""
        return self._unsupported("screenshot")
