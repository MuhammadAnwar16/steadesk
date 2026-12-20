"""The eval harness, without API calls.

- Every task file is valid, and its checks are fair: they fail on the untouched
  setup and pass once a reference solution has done the task.
- run_once drives the real Agent loop with a scripted model: pass, fail,
  budget stop, step limit.
- Cost math and the report.
"""

from __future__ import annotations

import asyncio
import csv
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from evals import checks as C
from evals.report import append_history, markdown, summarize, update_readme
from evals.runner import run_once
from evals.setup_steps import run_setup
from evals.spec import EvalTask, load_tasks, select_tasks
from steadesk.llms.pricing import request_cost
from steadesk.llms.views import ChatLLMResponse, ChatLLMUsage, ToolCall
from steadesk.orchestrator.usage import UsageTracker

TASKS = {t.id: t for t in load_tasks()}


# ── Reference solutions (what a correct agent leaves behind) ──────────────

def _xlsx(path: Path):
    from openpyxl import load_workbook
    return load_workbook(path)


def _solve_add_total(w: Path):
    wb = _xlsx(w / "sales.xlsx"); ws = wb["Data"]
    ws["A6"], ws["B6"] = "Total", "=SUM(B2:B5)"   # a formula: the check evaluates it
    wb.save(w / "sales.xlsx")


def _solve_new_budget(w: Path):
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = "Budget"
    for row in (["Item", "Cost"], ["Rent", 1200], ["Food", 400]):
        ws.append(row)
    wb.save(w / "budget.xlsx")


def _solve_summary(w: Path):
    wb = _xlsx(w / "sales.xlsx"); ws = wb.create_sheet("Summary")
    ws["A1"], ws["B1"] = "Best region", "South"
    wb.save(w / "sales.xlsx")


def _solve_average(w: Path):
    wb = _xlsx(w / "scores.xlsx"); ws = wb["Scores"]
    ws["D1"], ws["D2"] = "Average", "=AVERAGE(B2:B6)"
    wb.save(w / "scores.xlsx")


def _solve_price(w: Path):
    wb = _xlsx(w / "prices.xlsx"); wb["Products"]["B3"] = 19.99
    wb.save(w / "prices.xlsx")


def _solve_from_csv(w: Path):
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = "Contacts"
    with open(w / "contacts.csv", newline="") as f:
        for row in csv.reader(f):
            ws.append(row)
    wb.save(w / "contacts.xlsx")


def _solve_old_logs(w: Path):
    import time
    for p in (w / "logs").glob("*.log"):
        if time.time() - p.stat().st_mtime > 30 * 86400:
            p.unlink()


def _solve_move_images(w: Path):
    (w / "images").mkdir()
    for name in ("beach.jpg", "logo.png", "cat.JPG"):
        shutil.move(w / name, w / "images" / name)


def _solve_csv_filter(w: Path):
    with open(w / "orders.csv", newline="") as f:
        rows = list(csv.reader(f))
    with open(w / "big.csv", "w", newline="") as f:
        csv.writer(f).writerows([rows[0]] + [r for r in rows[1:] if float(r[2]) > 100])


SOLUTIONS = {
    "files-create-note": (lambda w: (w / "hello.txt").write_text("Hello from Steadesk\n"), ""),
    "files-rename": (lambda w: (w / "draft.txt").rename(w / "final.txt"), ""),
    "files-move-images": (_solve_move_images, ""),
    "files-delete-old-logs": (_solve_old_logs, ""),
    "files-find-largest": (None, "The largest file is `a/b/video-export.mov` (2 MB)."),
    "files-count-lines": (lambda w: (w / "count.txt").write_text("7\n"), ""),
    "files-append-line": (lambda w: (w / "todo.txt").open("a").write("- buy milk\n"), ""),
    "files-edit-config": (lambda w: (w / "app.ini").write_text((w / "app.ini").read_text().replace("debug=false", "debug=true")), ""),
    "files-merge": (lambda w: (w / "book.txt").write_text("".join((w / f"part{i}.txt").read_text() for i in (1, 2, 3))), ""),
    "files-scaffold-project": (lambda w: ((w / "demo/src").mkdir(parents=True), (w / "demo/tests").mkdir(), (w / "demo/README.md").write_text("# Demo\n")), ""),
    "files-sort-lines": (lambda w: (w / "sorted.txt").write_text("\n".join(sorted((w / "names.txt").read_text().split()))), ""),
    "files-dedupe": (lambda w: (w / "unique.txt").write_text("\n".join(dict.fromkeys((w / "emails.txt").read_text().split()))), ""),
    "shell-json-active-users": (lambda w: (w / "active.txt").write_text("\n".join(u["name"] for u in json.loads((w / "users.json").read_text()) if u["active"])), ""),
    "shell-csv-total": (None, "The total is **500.00**."),
    "shell-csv-filter": (_solve_csv_filter, ""),
    "shell-word-frequency": (None, '"Ship" appears most often (6 times).'),
    "shell-json-create": (lambda w: (w / "settings.json").write_text('{"theme": "dark", "fontSize": 14, "autosave": true}'), ""),
    "shell-count-markdown": (lambda w: (w / "count.txt").write_text("4"), ""),
    "excel-read-value": (None, "East had revenue of 150."),
    "excel-add-total": (_solve_add_total, ""),
    "excel-new-budget": (_solve_new_budget, ""),
    "excel-summary-sheet": (_solve_summary, ""),
    "excel-average": (_solve_average, ""),
    "excel-update-price": (_solve_price, ""),
    "excel-from-csv": (_solve_from_csv, ""),
    "web-page-heading": (lambda w: (w / "heading.txt").write_text("Example Domain"), ""),
    "web-json-field": (lambda w: (w / "title.txt").write_text("Sample Slide Show"), ""),
    "desktop-textedit-save": (lambda w: (w / "note.txt").write_text("Steadesk was here"), ""),
    "desktop-notepad-save": (lambda w: (w / "note.txt").write_text("Steadesk was here"), ""),
}


def test_suite_size_and_coverage():
    assert len(TASKS) >= 25
    assert {t.category for t in TASKS.values()} == {"files", "shell", "excel", "web", "desktop"}
    assert set(SOLUTIONS) == set(TASKS), "every task needs a reference solution here"


@pytest.mark.parametrize("task_id", sorted(TASKS))
def test_task_checks_are_fair(task_id, tmp_path):
    task = TASKS[task_id]
    run_setup(tmp_path, task.setup)
    before = C.run_checks(tmp_path, "", task.checks)
    assert not all(c["passed"] for c in before), "checks already pass before the agent did anything"

    solve, answer = SOLUTIONS[task_id]
    if solve:
        solve(tmp_path)
    after = C.run_checks(tmp_path, answer, task.checks)
    assert all(c["passed"] for c in after), after


def test_spec_rejects_bad_tasks():
    base = dict(id="x-task", title="t", category="files", prompt="do it in {workdir}", checks=[{"file_exists": "a"}])
    EvalTask.model_validate(base)
    with pytest.raises(ValueError, match="workdir"):
        EvalTask.model_validate({**base, "prompt": "no folder named"})
    with pytest.raises(ValueError, match="unknown check"):
        EvalTask.model_validate({**base, "checks": [{"file_is_nice": "a"}]})
    with pytest.raises(ValueError, match="unknown setup"):
        EvalTask.model_validate({**base, "setup": [{"format_disk": {}}]})


def test_select_tasks():
    tasks = list(TASKS.values())
    assert all(t.category != "desktop" for t in select_tasks(tasks, platform="macos"))
    assert [t.id for t in select_tasks(tasks, ["excel-add-*"])] == ["excel-add-total"]
    mac_desktop = select_tasks(tasks, categories=["desktop"], platform="macos")
    assert [t.id for t in mac_desktop] == ["desktop-textedit-save"]


def test_setup_and_checks_stay_in_the_folder(tmp_path):
    from steadesk.safety.paths import PathEscapeError
    with pytest.raises(PathEscapeError):
        run_setup(tmp_path, [{"write_file": {"path": "../escape.txt", "content": "x"}}])
    result = C.run_checks(tmp_path, "", [{"file_exists": "../../etc/passwd"}])
    assert result[0]["passed"] is False and "bad path" in result[0]["detail"]


def test_xlsx_cell_needs_formula_when_asked(tmp_path):
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = "S"
    ws.append([1]); ws.append([2]); ws["A3"] = 3   # typed value, not a formula
    wb.save(tmp_path / "w.xlsx")
    ok, detail = C.xlsx_cell(tmp_path, "", {"path": "w.xlsx", "sheet": "S", "cell": "A3", "formula_contains": "SUM"})
    assert not ok and "not a formula" in detail


# ── Pricing and usage ─────────────────────────────────────────────────────

def test_request_cost_anthropic_and_openai():
    # Anthropic reports cache tokens separately from prompt_tokens.
    u = ChatLLMUsage(prompt_tokens=1_000_000, completion_tokens=100_000, total_tokens=0,
                     cache_read_tokens=1_000_000, cache_write_tokens=0)
    assert request_cost("claude-opus-5-5", u) == pytest.approx(4.00 + 0.20 + 2.00)
    # OpenAI's prompt_tokens already include the cached ones.
    u = ChatLLMUsage(prompt_tokens=1_000_000, completion_tokens=0, total_tokens=0,
                     cache_read_tokens=400_000, prompt_includes_cache=True)
    assert request_cost("gpt-5.4", u) == pytest.approx(0.6 * 2.50 + 0.4 * 0.25)
    assert request_cost("gpt-5.4-2026-03-05", u) == request_cost("gpt-5.4", u)
    assert request_cost("some-local-model", u) is None


def test_haiku_long_context_tier():
    short = ChatLLMUsage(prompt_tokens=100_000, completion_tokens=0, total_tokens=0)
    long = ChatLLMUsage(prompt_tokens=100_001, completion_tokens=0, total_tokens=0)
    assert request_cost("claude-haiku-5-5", short) == pytest.approx(0.01)
    assert request_cost("claude-haiku-5-5", long) == pytest.approx(100_001 * 0.50 / 1e6)


def test_usage_tracker_totals_and_budget():
    t = UsageTracker(model="claude-sonnet-5-5", budget_usd=0.05)
    t.add(ChatLLMUsage(prompt_tokens=1000, completion_tokens=500, total_tokens=0, cache_read_tokens=9000))
    d = t.to_dict()
    assert d["input_tokens"] == 1000 and d["cache_read_tokens"] == 9000 and d["total_tokens"] == 10_500
    assert d["cache_hit_rate"] == 0.9 and not t.over_budget
    t.add(ChatLLMUsage(prompt_tokens=10_000, completion_tokens=5_000, total_tokens=0))
    assert t.over_budget and t.llm_calls == 2
    unknown = UsageTracker(model="mystery", budget_usd=0.01)
    unknown.add(ChatLLMUsage(prompt_tokens=10**7, completion_tokens=0, total_tokens=0))
    assert unknown.to_dict()["cost_usd"] is None and not unknown.over_budget


# ── run_once through the real Agent loop, scripted model ─────────────────

needs_desktop_os = pytest.mark.skipif(sys.platform not in ("darwin", "win32"), reason="Agent needs macOS or Windows")


class ScriptedLLM:
    """Answers each model call from a script; each entry sees the run's prompt."""

    provider = "fake"

    def __init__(self, script, model_name="claude-sonnet-5-5", usage=None):
        self.script, self.model_name, self.calls = list(script), model_name, 0
        self.usage = usage or ChatLLMUsage(prompt_tokens=2000, completion_tokens=200, total_tokens=2200)

    def invoke(self, messages, tools=None):
        prompt = next(m.content for m in messages if type(m).__name__ == "HumanMessage")
        step = self.script[min(self.calls, len(self.script) - 1)]
        self.calls += 1
        name, args = step(prompt)
        return ChatLLMResponse(tool_calls=[ToolCall(id=f"c{self.calls}", name=name, arguments=args)], usage=self.usage)


def _workdir(prompt: str) -> str:
    return prompt.split("folder ", 1)[1].split(" containing", 1)[0]


def _write_hello(prompt):
    path = os.path.join(_workdir(prompt), "hello.txt")
    if sys.platform == "win32":
        return "shell", {"command": f"Set-Content -Path '{path}' -Value 'Hello from Steadesk'"}
    return "shell", {"command": f"printf 'Hello from Steadesk' > '{path}'"}


@pytest.fixture
def quiet_logs(tmp_path, monkeypatch):
    import steadesk.logs.logger as logger
    monkeypatch.setattr(logger, "LOGS_DIR", tmp_path / "session-logs")


@needs_desktop_os
def test_run_once_pass(tmp_path, quiet_logs):
    llm = ScriptedLLM([_write_hello, lambda p: ("done", {"answer": "Created hello.txt"})])
    r = asyncio.run(run_once(TASKS["files-create-note"], lambda: llm, log_path=tmp_path / "run.log"))
    assert r.passed, (r.error, r.checks)
    assert r.steps == 2 and r.usage["llm_calls"] == 2 and r.cost_usd > 0
    assert len(r.approvals) == 1 and r.approvals[0].startswith("shell:")   # the write was approved, and recorded
    assert "Step 1" in (tmp_path / "run.log").read_text()                   # debug output went to the log


@needs_desktop_os
def test_run_once_fail_when_nothing_done(quiet_logs):
    llm = ScriptedLLM([lambda p: ("done", {"answer": "All done!"})])
    r = asyncio.run(run_once(TASKS["files-create-note"], lambda: llm))
    assert not r.passed and r.error is None
    assert r.checks[0]["detail"] == "hello.txt is missing"


@needs_desktop_os
def test_run_once_budget_stops_the_task(quiet_logs):
    pricey = ChatLLMUsage(prompt_tokens=200_000, completion_tokens=10_000, total_tokens=0)   # ~$0.50 per call
    llm = ScriptedLLM([lambda p: ("shell", {"command": "echo hi"})], usage=pricey)
    r = asyncio.run(run_once(TASKS["files-create-note"], lambda: llm, budget_usd=0.40))
    assert not r.passed and "budget" in r.error and llm.calls == 1


@needs_desktop_os
def test_run_once_step_limit(quiet_logs):
    llm = ScriptedLLM([lambda p: ("shell", {"command": "echo still going"})])
    r = asyncio.run(run_once(TASKS["files-count-lines"], lambda: llm))   # max_steps: 8
    assert not r.passed and "limit of 8 steps" in r.error and llm.calls == 8


# ── Report ────────────────────────────────────────────────────────────────

def _result(task, passed, cost=0.02, steps=3):
    return {"task_id": task, "run": 1, "model": "claude-sonnet-5-5", "passed": passed, "steps": steps,
            "wall_s": 10.0, "cost_usd": cost, "usage": {"total_tokens": 1000}, "error": None if passed else "boom",
            "checks": []}


def test_summary_markdown_history_and_readme(tmp_path):
    results = [_result("a", True), _result("a", False), _result("b", True), _result("b", True)]
    s = summarize(results)
    assert s["success_rate"] == 0.75 and s["total_cost_usd"] == 0.08 and s["tasks"] == 2
    md = markdown(s, "baseline")
    assert "75% success over 2 tasks x 2 runs" in md and "| `a` | 1/2 |" in md and "`a`: boom" in md

    history = tmp_path / "history.csv"
    append_history(s, "baseline", history)
    append_history(s, "second", history)
    rows = list(csv.DictReader(history.open()))
    assert [r["label"] for r in rows] == ["baseline", "second"] and rows[0]["success_rate"] == "0.75"

    readme = tmp_path / "README.md"
    readme.write_text("intro\n<!-- evals:start -->\nold\n<!-- evals:end -->\nouter\n")
    assert update_readme(readme, s, "baseline")
    text = readme.read_text()
    assert "old" not in text and "75% success" in text and text.endswith("outer\n")
