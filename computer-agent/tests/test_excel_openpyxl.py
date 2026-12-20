"""Tests for the file-based (openpyxl) Excel backend and the excel tool dispatch.

Runs on any OS, no Excel needed:  python -m pytest tests/test_excel_openpyxl.py -q
"""

from __future__ import annotations

import json
import logging
import sys
import re
import zipfile

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, Reference

from steadesk.orchestrator import excel as excel_pkg
from steadesk.orchestrator.excel import (
    ExcelError,
    ExcelUnsupportedError,
    create_excel_backend,
    describe_file_change,
    get_excel_backend,
    reset_excel_backend,
    resolve_path,
    select_backend_name,
)
from steadesk.orchestrator.excel.openpyxl_backend import OpenpyxlBackend, scan_unpreserved_parts
from steadesk.orchestrator.registry.views import ToolResult
from steadesk.orchestrator.tools.excel_schema import ExcelAction
from steadesk.orchestrator.tools.excel_tool import excel


@pytest.fixture(autouse=True)
def _fresh_backend(monkeypatch, tmp_path):
    monkeypatch.delenv("STEADESK_EXCEL_BACKEND", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))  # relative paths resolve against home
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    reset_excel_backend()
    yield
    reset_excel_backend()


def run(**args):
    """Call the excel tool the way the registry does: validate, drop None, invoke."""
    call_args = ExcelAction.model_validate(args).model_dump(exclude_none=True)
    out = excel.function(**call_args)
    if isinstance(out, ToolResult):
        raise AssertionError(out.error)
    return out if out == "Not found." else json.loads(out)


SALES = [
    ["Region", "Q1", "Q2", "Total"],
    ["North", 100, 120, "=SUM(B2:C2)"],
    ["South", 80, 95, "=SUM(B3:C3)"],
    ["East", 130, 110, "=SUM(B4:C4)"],
]


def _workbook_with_chart(path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    for row in SALES:
        ws.append([v for v in row])
    chart = BarChart()
    chart.add_data(Reference(ws, min_col=2, min_row=1, max_row=4), titles_from_data=True)
    ws.add_chart(chart, "F2")
    wb.save(path)


# ── Backend selection ────────────────────────────────────────────────────

def test_default_backend_is_openpyxl():
    assert select_backend_name() == "openpyxl"
    assert isinstance(get_excel_backend(), OpenpyxlBackend)
    assert get_excel_backend() is get_excel_backend()  # cached singleton


@pytest.mark.parametrize("value", ["auto", "openpyxl", "OPENPYXL", "", "nonsense"])
def test_env_values_that_select_openpyxl(monkeypatch, value):
    monkeypatch.setenv("STEADESK_EXCEL_BACKEND", value)
    assert select_backend_name() == "openpyxl"
    assert isinstance(create_excel_backend(), OpenpyxlBackend)


def test_xlwings_request_falls_back_off_windows(monkeypatch, caplog):
    monkeypatch.setenv("STEADESK_EXCEL_BACKEND", "xlwings")
    monkeypatch.setattr(excel_pkg.sys, "platform", "darwin")
    with caplog.at_level(logging.WARNING):
        assert select_backend_name() == "openpyxl"
        assert isinstance(create_excel_backend(), OpenpyxlBackend)
    assert "Windows" in caplog.text


def test_xlwings_request_falls_back_when_not_installed(monkeypatch, caplog):
    monkeypatch.setenv("STEADESK_EXCEL_BACKEND", "xlwings")
    monkeypatch.setattr(excel_pkg.sys, "platform", "win32")
    monkeypatch.setattr(excel_pkg.importlib.util, "find_spec", lambda name: None)
    with caplog.at_level(logging.WARNING):
        assert select_backend_name() == "openpyxl"
    assert "not installed" in caplog.text


def test_xlwings_selected_on_windows_when_importable(monkeypatch):
    monkeypatch.setenv("STEADESK_EXCEL_BACKEND", "xlwings")
    monkeypatch.setattr(excel_pkg.sys, "platform", "win32")
    monkeypatch.setattr(excel_pkg.importlib.util, "find_spec", lambda name: object())
    assert select_backend_name() == "xlwings"


def test_importing_the_tool_loads_nothing_windows_only():
    assert "xlwings" not in sys.modules
    assert "steadesk.orchestrator.excel.xlwings_backend" not in sys.modules


# ── End-to-end through the tool ──────────────────────────────────────────

def test_full_workflow_create_edit_save_reopen(tmp_path):
    path = tmp_path / "sales.xlsx"
    res = run(action="file", operation="create", file_path=str(path))
    assert res["success"] and path.exists()
    assert res["sheets"] == ["Sheet"]

    run(action="sheet", operation="rename", old_name="Sheet", new_name="Data")
    res = run(action="range", operation="write", sheet_name="Data", address="A1", values=SALES)
    assert res["address"] == "A1:D4" and res["formulas_written"] == 3
    run(action="range", operation="write", sheet_name="Data", address="A6", values=[["Grand", "=SUM(D2:D4)"]])

    run(action="range", operation="format", sheet_name="Data", address="A1:D1", bold=True,
        bg_color=[0, 112, 192], font_color=[255, 255, 255], h_align="center", border="thin")
    run(action="range", operation="format", sheet_name="Data", address="B2:D4", number_format="#,##0.00")
    run(action="range", operation="format", sheet_name="Data", address="A1:A6", column_width=18)
    run(action="range", operation="freeze_panes", sheet_name="Data", address="A2")

    res = run(action="table", operation="create", sheet_name="Data", range_address="A1:D4",
              table_name="Sales", style="TableStyleMedium9")
    assert res["range"] == "A1:D4"
    res = run(action="chart", operation="create", sheet_name="Data", source_range="A1:C4",
              chart_type="column_clustered", chart_name="ByRegion")
    assert res["anchor"] == "E1"
    run(action="chart", operation="set_title", chart_name="ByRegion", title="Sales by region")
    run(action="chart", operation="set_axis_title", chart_name="ByRegion", axis="y", title="Units")
    run(action="chart", operation="create", sheet_name="Data", source_range="A1:B4",
        chart_type="pie", chart_name="Share", target_range="E20")

    res = run(action="file", operation="save")
    assert res["file_path"] == str(path)

    # Saving again in place is fine: this session wrote the file (charts are in memory).
    run(action="range", operation="write", sheet_name="Data", address="F1", values=[["ok"]])
    run(action="file", operation="save")

    # Reading formulas: formula returned, no cached value (openpyxl never calculated it).
    res = run(action="range", operation="read", sheet_name="Data", address="A1:D4")
    assert res["values"][1] == ["North", 100, 120, "=SUM(B2:C2)"]
    assert res["formula_cells"]["D2"] == {"formula": "=SUM(B2:C2)", "cached_value": None}
    assert "does not calculate" in res["note"]
    run(action="file", operation="close")

    wb = load_workbook(path)
    ws = wb["Data"]
    assert ws["D2"].value == "=SUM(B2:C2)"
    assert ws["B6"].value == "=SUM(D2:D4)"
    assert ws["A1"].font.bold is True
    assert ws["A1"].fill.start_color.rgb == "FF0070C0"
    assert ws["A1"].font.color.rgb == "FFFFFFFF"
    assert ws["A1"].alignment.horizontal == "center"
    assert ws["A1"].border.left.style == "thin"
    assert ws["B2"].number_format == "#,##0.00"
    assert ws.column_dimensions["A"].width == 18
    assert ws.freeze_panes == "A2"
    assert "Sales" in ws.tables and ws.tables["Sales"].ref == "A1:D4"
    assert ws.tables["Sales"].tableStyleInfo.name == "TableStyleMedium9"
    assert wb.calculation.fullCalcOnLoad is True
    with zipfile.ZipFile(path) as z:
        charts = [n for n in z.namelist() if n.startswith("xl/charts/chart")]
    assert len(charts) == 2


def test_cached_formula_value_is_reported(tmp_path):
    # Simulate a file last saved by Excel: formula plus a cached result in the XML.
    path = tmp_path / "calc.xlsx"
    wb = Workbook()
    wb.active["A1"], wb.active["A2"], wb.active["A3"] = 2, 3, "=A1+A2"
    wb.save(path)
    _inject_cached_value(path, "A3", "5")

    run(action="file", operation="open", file_path=str(path))
    res = run(action="range", operation="read", sheet_name="Sheet", address="A1:A3")
    assert res["formula_cells"]["A3"] == {"formula": "=A1+A2", "cached_value": 5}
    # Once the cell is rewritten, the old cached value is no longer reported.
    run(action="range", operation="write", sheet_name="Sheet", address="A3", values=[["=A1*A2"]])
    res = run(action="range", operation="read", sheet_name="Sheet", address="A3")
    assert res["formula_cells"]["A3"]["cached_value"] is None


def _inject_cached_value(path, coord, value):
    with zipfile.ZipFile(path) as z:
        items = {n: z.read(n) for n in z.namelist()}
    xml = items["xl/worksheets/sheet1.xml"].decode()
    start = xml.index(f'<c r="{coord}"')
    end = xml.index("</c>", start)
    # Drop the empty value element; openpyxl writes <v /> or <v></v> depending on whether lxml is installed.
    cell = re.sub(r"<v\s*/>|<v></v>", "", xml[start:end])
    xml = xml[:start] + cell + f"<v>{value}</v>" + xml[end:]
    items["xl/worksheets/sheet1.xml"] = xml.encode()
    with zipfile.ZipFile(path, "w") as z:
        for n, data in items.items():
            z.writestr(n, data)


def test_ported_smoke_sequence(tmp_path):
    """The operations of the old experimental live-Excel smoke test, on the file backend."""
    path = tmp_path / "excel_tool_test.xlsx"
    run(action="file", operation="create", file_path=str(path))
    run(action="file", operation="save")

    assert len(run(action="sheet", operation="list")) == 1
    run(action="sheet", operation="create", name="TestSheet")
    run(action="sheet", operation="rename", old_name="TestSheet", new_name="DataSheet")
    run(action="sheet", operation="copy", source="DataSheet", new_name="DataCopy")
    run(action="sheet", operation="move", name="DataCopy", before="DataSheet")
    assert [s["name"] for s in run(action="sheet", operation="list")] == ["Sheet", "DataCopy", "DataSheet"]
    run(action="sheet", operation="tab_color", name="DataSheet", color=[0, 112, 192])
    assert run(action="sheet", operation="tab_color", name="DataSheet")["color"] == "FF0070C0"
    run(action="sheet", operation="delete", name="DataCopy")
    run(action="sheet", operation="visibility", name="Sheet", visible=False)
    assert run(action="sheet", operation="visibility", name="Sheet")["visible"] is False

    data = [
        ["Name", "Age", "Score", "City"],
        ["Alice", 30, 95.5, "NYC"],
        ["Bob", 25, 88.0, "LA"],
        ["Carol", 35, 92.3, "CHI"],
        ["Dave", 28, 76.8, "NYC"],
        ["Eve", 32, 99.1, "LA"],
    ]
    run(action="range", operation="write", sheet_name="DataSheet", address="A1", values=data)
    res = run(action="range", operation="read", sheet_name="DataSheet", address="A1:D6")
    assert (res["row_count"], res["column_count"]) == (6, 4)
    assert run(action="range", operation="read", sheet_name="DataSheet", address="A:A")["row_count"] == 6
    run(action="range", operation="autofit", sheet_name="DataSheet", address="A1:D6")
    run(action="range", operation="sort", sheet_name="DataSheet", address="A1:D6", key_column=3, ascending=False)
    names = run(action="range", operation="read", sheet_name="DataSheet", address="A2:A6")["values"]
    assert [r[0] for r in names] == ["Eve", "Alice", "Carol", "Bob", "Dave"]
    assert run(action="range", operation="find", sheet_name="DataSheet", search_text="alice")["address"] == "A3"
    assert run(action="range", operation="find", sheet_name="DataSheet", search_text="zzz") == "Not found."
    assert run(action="range", operation="replace", sheet_name="DataSheet",
               find_text="NYC", replace_text="New York")["cells_changed"] == 2
    run(action="range", operation="merge", sheet_name="DataSheet", address="F1:G1")
    run(action="range", operation="unmerge", sheet_name="DataSheet", address="F1:G1")
    used = run(action="range", operation="used", sheet_name="DataSheet")
    assert used["address"].startswith("A1:") and used["row_count"] == 6
    summary = run(action="range", operation="summary", sheet_name="DataSheet", address="B2:B6")
    assert summary["sum"] == 150 and summary["max"] == 35
    run(action="range", operation="set_hyperlink", sheet_name="DataSheet", address="F2",
        url="https://example.com", display_text="Example Link")
    run(action="range", operation="set_validation", sheet_name="DataSheet", address="F3",
        validation_type="list", formula="Option1,Option2,Option3")

    run(action="table", operation="create", sheet_name="DataSheet", range_address="A1:D6",
        table_name="SalesData", style="TableStyleMedium2")
    assert len(run(action="table", operation="list")) == 1
    assert run(action="table", operation="read", table_name="SalesData")["row_count"] == 5
    run(action="table", operation="add_row", table_name="SalesData", values=["Frank", 29, 85.5, "Boston"])
    run(action="table", operation="add_column", table_name="SalesData", column_name="Grade")
    info = run(action="table", operation="read", table_name="SalesData")
    assert info["range"] == "A1:E7" and info["columns"][-1] == "Grade"
    run(action="table", operation="sort", table_name="SalesData", column_name="Score", ascending=True)
    assert run(action="table", operation="get_data", table_name="SalesData")["data"][0][0] == "Dave"
    run(action="table", operation="set_style", table_name="SalesData", style="TableStyleLight9")
    with pytest.raises(ExcelUnsupportedError, match="totals row"):
        run(action="table", operation="toggle_totals", table_name="SalesData", show=True)

    run(action="chart", operation="create", sheet_name="DataSheet", source_range="A1:C7",
        chart_type="column_clustered", chart_name="TestChart")
    run(action="chart", operation="set_title", chart_name="TestChart", title="Sales Analysis")
    run(action="chart", operation="set_axis_title", chart_name="TestChart", axis="x", title="Employee")
    run(action="chart", operation="set_legend", chart_name="TestChart", show=True, legend_position="bottom")
    run(action="chart", operation="move", chart_name="TestChart", width=500, height=350)
    run(action="chart", operation="set_type", chart_name="TestChart", chart_type="bar_clustered")
    charts = run(action="chart", operation="list")
    assert charts[0]["chart_type"] == "bar_clustered" and charts[0]["title"] == "Sales Analysis"
    run(action="chart", operation="create_from_table", table_name="SalesData", chart_type="line",
        chart_name="Trend")
    run(action="chart", operation="delete", chart_name="Trend")
    assert len(run(action="chart", operation="list")) == 1

    with pytest.raises(ExcelUnsupportedError, match="PivotTables need Excel"):
        run(action="pivot", operation="create_from_range", source_sheet="DataSheet", source_range="A1:D6",
            dest_sheet="DataSheet", dest_cell="H1", pivot_name="P")

    assert run(action="calc", operation="get_mode")["mode"] == "automatic"
    run(action="calc", operation="set_mode", calc_mode="manual")
    with pytest.raises(ExcelUnsupportedError, match="no calculation engine"):
        run(action="calc", operation="calculate")
    run(action="calc", operation="set_mode", calc_mode="automatic")

    run(action="named_range", operation="create", range_name="ScoreRange", refers_to="=DataSheet!$C$2:$C$6")
    assert run(action="named_range", operation="list")[0]["refers_to"] == "=DataSheet!$C$2:$C$6"
    run(action="named_range", operation="update", range_name="ScoreRange", refers_to="=DataSheet!$C$2:$C$7")
    run(action="named_range", operation="delete", range_name="ScoreRange")
    assert run(action="named_range", operation="list") == []

    run(action="cond_format", operation="add_rule", sheet_name="DataSheet", address="C2:C7",
        rule_type="cell_value", operator="greater", value1="90", bg_color=[146, 208, 80])
    run(action="cond_format", operation="add_rule", sheet_name="DataSheet", address="C2:C7",
        rule_type="cell_value", operator="less", value1="80", font_color=[255, 0, 0])
    run(action="cond_format", operation="add_rule", sheet_name="DataSheet", address="A2:A7",
        rule_type="duplicate")

    with pytest.raises(ExcelUnsupportedError, match="no renderer"):
        run(action="screenshot", sheet_name="DataSheet")

    run(action="file", operation="save")
    run(action="file", operation="close")

    wb = load_workbook(path)
    ws = wb["DataSheet"]
    assert wb["Sheet"].sheet_state == "hidden"
    assert ws.tables["SalesData"].ref == "A1:E7"
    assert ws["F2"].hyperlink.target == "https://example.com"
    assert ws.data_validations.dataValidation[0].formula1 == '"Option1,Option2,Option3"'
    assert len(ws.conditional_formatting) == 2
    assert wb.calculation.calcMode == "auto"


def test_relative_and_tilde_paths_resolve_against_home(tmp_path):
    run(action="file", operation="create", file_path="Desktop.xlsx")
    assert (tmp_path / "Desktop.xlsx").exists()
    run(action="file", operation="save", save_as="~/copy.xlsx")
    assert (tmp_path / "copy.xlsx").exists()
    assert resolve_path("C:\\Users\\me\\x.xlsx") == "C:\\Users\\me\\x.xlsx"


def test_unsupported_and_invalid_operations_give_clear_errors(tmp_path):
    with pytest.raises(ExcelError, match="No workbook is open"):
        run(action="range", operation="read", sheet_name="Sheet", address="A1")
    with pytest.raises(ExcelUnsupportedError, match="openpyxl Excel backend.*running Excel"):
        run(action="file", operation="connect", name_or_path="Book1")
    run(action="file", operation="create", file_path=str(tmp_path / "e.xlsx"))
    with pytest.raises(ExcelError, match="Missing required parameter 'address'"):
        run(action="range", operation="read", sheet_name="Sheet")
    with pytest.raises(ExcelError, match="Sheet 'Nope' not found"):
        run(action="range", operation="read", sheet_name="Nope", address="A1")
    with pytest.raises(ExcelError, match="already exists"):
        run(action="file", operation="create", file_path=str(tmp_path / "e.xlsx"))
    with pytest.raises(ExcelError, match=r"\.xls format"):
        run(action="file", operation="save", save_as=str(tmp_path / "old.xls"))
    run(action="range", operation="write", sheet_name="Sheet", address="A1", values=[["x", "=1+1"]])
    with pytest.raises(ExcelError, match="formula references"):
        run(action="range", operation="sort", sheet_name="Sheet", address="A1:B1", has_header=False)


def test_create_without_path_needs_a_path_to_save(tmp_path):
    run(action="file", operation="create")
    with pytest.raises(ExcelError, match="never been saved"):
        run(action="file", operation="save")
    run(action="file", operation="save", file_path=str(tmp_path / "new.xlsx"))
    assert (tmp_path / "new.xlsx").exists()


def test_quit_discards_and_resets_backend(tmp_path):
    run(action="file", operation="create")
    first = get_excel_backend()
    res = run(action="file", operation="quit")
    assert "discarded" in res["note"]
    assert get_excel_backend() is not first


# ── Data-loss guard ──────────────────────────────────────────────────────

def test_scan_finds_charts_and_ignores_plain_files(tmp_path):
    with_chart = tmp_path / "chart.xlsx"
    _workbook_with_chart(with_chart)
    plain = tmp_path / "plain.xlsx"
    Workbook().save(plain)
    assert "charts" in scan_unpreserved_parts(str(with_chart))
    assert scan_unpreserved_parts(str(plain)) == []
    assert scan_unpreserved_parts(str(tmp_path / "missing.xlsx")) == []


def test_guard_refuses_in_place_save_of_file_with_chart(tmp_path):
    path = tmp_path / "report.xlsx"
    _workbook_with_chart(path)
    before = path.read_bytes()

    res = run(action="file", operation="open", file_path=str(path))
    assert "charts" in res["warning"] and "save_as" in res["warning"]
    run(action="range", operation="write", sheet_name="Data", address="A10", values=[["edited"]])

    with pytest.raises(ExcelError, match=r"Refusing to overwrite .*charts.*NEW file name"):
        run(action="file", operation="save")
    with pytest.raises(ExcelError, match="Refusing to overwrite"):
        run(action="file", operation="save", file_path=str(path))
    with pytest.raises(ExcelError, match="Refusing to overwrite"):
        run(action="file", operation="close")  # close saves by default
    assert path.read_bytes() == before  # original never touched

    res = run(action="file", operation="save", save_as=str(tmp_path / "report - edited.xlsx"))
    assert res["original_untouched"] == str(path)
    assert load_workbook(tmp_path / "report - edited.xlsx")["Data"]["A10"].value == "edited"
    # The new file was written by us from the in-memory workbook: saving it again is fine.
    run(action="file", operation="save")
    # ...but overwriting the original via save_as is still refused.
    with pytest.raises(ExcelError, match="Refusing to overwrite"):
        run(action="file", operation="save", save_as=str(path))
    assert path.read_bytes() == before


def test_guard_refuses_overwriting_other_file_with_chart(tmp_path):
    victim = tmp_path / "victim.xlsx"
    _workbook_with_chart(victim)
    run(action="file", operation="create")
    with pytest.raises(ExcelError, match="Refusing to overwrite"):
        run(action="file", operation="save", save_as=str(victim))


def test_plain_existing_file_saves_in_place(tmp_path):
    path = tmp_path / "plain.xlsx"
    Workbook().save(path)
    run(action="file", operation="open", file_path=str(path))
    run(action="range", operation="write", sheet_name="Sheet", address="A1", values=[[42]])
    run(action="file", operation="save")
    assert load_workbook(path)["Sheet"]["A1"].value == 42


def test_reopened_file_with_session_chart_is_protected(tmp_path):
    path = tmp_path / "mine.xlsx"
    run(action="file", operation="create", file_path=str(path))
    run(action="range", operation="write", sheet_name="Sheet", address="A1", values=SALES)
    run(action="chart", operation="create", sheet_name="Sheet", source_range="A1:B4", chart_type="line")
    run(action="file", operation="close")
    run(action="file", operation="open", file_path=str(path))
    with pytest.raises(ExcelError, match="Refusing to overwrite"):
        run(action="file", operation="save")


def test_xlsm_keeps_vba_and_requires_xlsm(tmp_path):
    path = tmp_path / "macro.xlsm"
    Workbook().save(path)
    # Turn it into a macro workbook as far as the guard is concerned.
    with zipfile.ZipFile(path, "a") as z:
        z.writestr("xl/vbaProject.bin", b"fake vba")
    assert scan_unpreserved_parts(str(path)) == ["VBA macros"]
    assert scan_unpreserved_parts(str(path), keep_vba=True) == []
    run(action="file", operation="open", file_path=str(path))
    with pytest.raises(ExcelError, match=r"\.xlsm"):
        run(action="file", operation="save", save_as=str(tmp_path / "macro.xlsx"))
    run(action="file", operation="save")
    run(action="file", operation="close")
    with zipfile.ZipFile(path) as z:
        assert z.read("xl/vbaProject.bin") == b"fake vba"


# ── describe_file_change ─────────────────────────────────────────────────

def test_describe_file_change(tmp_path):
    existing = tmp_path / "sales.xlsx"
    Workbook().save(existing)
    new = tmp_path / "new.xlsx"

    assert describe_file_change({"action": "range", "operation": "write"}) is None
    assert describe_file_change({"action": "file", "operation": "open", "file_path": str(existing)}) is None
    assert describe_file_change({"action": "file", "operation": "create"}) is None
    assert describe_file_change({"action": "file", "operation": "quit"}) is None
    assert describe_file_change({"action": "file", "operation": "close", "save_on_close": False}) is None
    assert describe_file_change("garbage") is None

    assert describe_file_change({"action": "file", "operation": "create", "file_path": str(new)}) == \
        f"Create new workbook {new}"
    assert describe_file_change({"action": "file", "operation": "create", "file_path": str(existing)}) == \
        f"Overwrite {existing} with a new empty workbook"
    assert describe_file_change({"action": "file", "operation": "save", "save_as": str(new)}) == \
        f"Save the open workbook as new file {new}"
    assert describe_file_change({"action": "file", "operation": "save", "file_path": str(existing)}) == \
        f"Overwrite {existing} with the open workbook"
    assert describe_file_change({"action": "file", "operation": "save"}) == "Save changes to the open workbook"
    assert describe_file_change({"action": "screenshot", "path": "shot.png"}) == \
        f"Write a screenshot image to {tmp_path / 'shot.png'}"
    # Relative paths resolve against home, like the tool does.
    assert describe_file_change({"action": "file", "operation": "create", "file_path": "Desktop/x.xlsx"}) == \
        f"Create new workbook {tmp_path / 'Desktop' / 'x.xlsx'}"

    # With a workbook open, plain save/close name its file.
    run(action="file", operation="open", file_path=str(existing))
    assert describe_file_change({"action": "file", "operation": "save"}) == f"Save changes to {existing}"
    assert describe_file_change({"action": "file", "operation": "save", "file_path": str(existing)}) == \
        f"Save changes to {existing}"
    assert describe_file_change({"action": "file", "operation": "close"}) == \
        f"Save changes to {existing} and close it"
