"""Live-Excel smoke test for the xlwings backend (ported from experimental/excelTool).

Needs Windows with Excel and xlwings installed, and opts in explicitly because
it starts (or attaches to) Excel on the desktop:

    set STEADESK_EXCEL_LIVE_TESTS=1
    python -m pytest tests/test_excel_xlwings_live.py -q
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform != "win32"
    or importlib.util.find_spec("xlwings") is None
    or os.environ.get("STEADESK_EXCEL_LIVE_TESTS") != "1",
    reason="live Excel test: Windows + Excel + xlwings, and STEADESK_EXCEL_LIVE_TESTS=1",
)


def test_live_excel_smoke():
    from steadesk.orchestrator.excel.xlwings_backend import XlwingsBackend

    tmp_path = os.path.join(tempfile.gettempdir(), "excel_tool_test.xlsx")
    if os.path.exists(tmp_path):
        os.remove(tmp_path)
    ctrl = XlwingsBackend(visible=True)
    try:
        # ── FILE OPS ──
        result = ctrl.create(tmp_path)
        assert result["success"]
        ctrl.save()

        # ── SHEET OPS ──
        assert ctrl.sheet_list()
        ctrl.sheet_create("TestSheet")
        ctrl.sheet_rename("TestSheet", "DataSheet")
        ctrl.sheet_copy("DataSheet", "DataCopy")
        ctrl.sheet_move("DataCopy", after="DataSheet")
        ctrl.sheet_tab_color("DataSheet", (0, 112, 192))
        ctrl.sheet_delete("DataCopy")

        # ── RANGE OPS ──
        data = [
            ["Name", "Age", "Score", "City"],
            ["Alice", 30, 95.5, "NYC"],
            ["Bob", 25, 88.0, "LA"],
            ["Carol", 35, 92.3, "CHI"],
            ["Dave", 28, 76.8, "NYC"],
            ["Eve", 32, 99.1, "LA"],
        ]
        ctrl.range_write("DataSheet", "A1", data)
        assert ctrl.range_read("DataSheet", "A1:D6")["row_count"] == 6
        ctrl.range_format("DataSheet", "A1:D1", bold=True, bg_color=(0, 112, 192), font_color=(255, 255, 255))
        ctrl.range_format("DataSheet", "C2:C6", number_format="0.0")
        ctrl.range_autofit("DataSheet", "A1:D6")
        ctrl.range_sort("DataSheet", "A1:D6", key_column=3, ascending=False)
        ctrl.range_find("DataSheet", "Alice")
        ctrl.range_replace("DataSheet", "NYC", "New York")
        ctrl.range_merge("DataSheet", "F1:G1")
        ctrl.range_unmerge("DataSheet", "F1:G1")
        ctrl.range_used("DataSheet")
        ctrl.range_set_hyperlink("DataSheet", "F2", "https://example.com", "Example Link")
        ctrl.range_set_validation("DataSheet", "F3", "list", "Option1,Option2,Option3")

        # ── TABLE OPS ──
        ctrl.table_create("DataSheet", "A1:D6", "SalesData", style="TableStyleMedium2")
        ctrl.table_list()
        ctrl.table_read("SalesData")
        ctrl.table_get_data("SalesData")
        ctrl.table_add_row("SalesData", ["Frank", 29, 85.5, "Boston"])
        ctrl.table_add_column("SalesData", "Grade")
        ctrl.table_toggle_totals("SalesData", True)
        ctrl.table_set_column_total("SalesData", "Score", "average")
        ctrl.table_sort("SalesData", "Score", ascending=False)
        ctrl.table_set_style("SalesData", "TableStyleLight9")

        # ── CHART OPS ──
        ctrl.chart_create("DataSheet", "A1:D6", "column_clustered", "TestChart")
        ctrl.chart_set_title("TestChart", "Sales Analysis")
        ctrl.chart_set_axis_title("TestChart", "x", "Employee")
        ctrl.chart_set_axis_title("TestChart", "y", "Value")
        ctrl.chart_set_legend("TestChart", True, "bottom")
        ctrl.chart_move("TestChart", width=500, height=350)
        ctrl.chart_list()
        ctrl.chart_set_type("TestChart", "bar_clustered")

        # ── PIVOT TABLE OPS ──
        ctrl.sheet_create("PivotSheet")
        ctrl.pivot_create_from_range(
            "DataSheet", "A1:D6", "PivotSheet", "A1", "TestPivot"
        )
        ctrl.pivot_add_field("TestPivot", "City", "row")
        ctrl.pivot_add_field("TestPivot", "Score", "value", function="average", number_format="0.0")
        ctrl.pivot_list_fields("TestPivot")
        ctrl.pivot_set_layout("TestPivot", "tabular")
        ctrl.pivot_set_grand_totals("TestPivot", rows=True, columns=False)
        ctrl.pivot_refresh("TestPivot")
        ctrl.pivot_list()

        # ── CALCULATION OPS ──
        ctrl.calc_get_mode()
        ctrl.calc_set_mode("manual")
        ctrl.calc_calculate()
        ctrl.calc_set_mode("automatic")

        # ── NAMED RANGES ──
        ctrl.named_range_create("ScoreRange", "=DataSheet!$C$2:$C$6")
        ctrl.named_range_list()
        ctrl.named_range_update("ScoreRange", "=DataSheet!$C$2:$C$7")
        ctrl.named_range_delete("ScoreRange")

        # ── CONDITIONAL FORMATTING ──
        ctrl.cond_format_add_rule(
            "DataSheet", "C2:C7",
            rule_type="cell_value", operator="greater", value1="90",
            bg_color=(146, 208, 80),  # green
        )
        ctrl.cond_format_add_rule(
            "DataSheet", "C2:C7",
            rule_type="cell_value", operator="less", value1="80",
            font_color=(255, 0, 0),  # red text
        )

        # ── SCREENSHOT ──
        ctrl.screenshot("DataSheet")

        # ── CLEANUP ──
        ctrl.chart_delete("TestChart")
        ctrl.table_toggle_totals("SalesData", False)
        ctrl.save()
    finally:
        try:
            ctrl.close(save=False)
        except Exception:
            pass
        ctrl.quit()  # only quits Excel if this test started it (_owns_app)
