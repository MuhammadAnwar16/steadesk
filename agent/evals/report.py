"""Summaries of eval runs: per-task table, overall numbers, history over time."""

from __future__ import annotations

import csv
import json
import re
import statistics
import subprocess
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

RESULTS_DIR = Path(__file__).parent / "results"
HISTORY_FILE = RESULTS_DIR / "history.csv"
HISTORY_FIELDS = ["date", "label", "model", "commit", "tasks", "runs", "success_rate",
                  "avg_steps", "avg_cost_usd", "total_cost_usd", "median_wall_s"]
README_START, README_END = "<!-- evals:start -->", "<!-- evals:end -->"


def _mean(values: list[float]) -> float | None:
    return round(statistics.fmean(values), 4) if values else None


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    by_task: dict[str, list[dict]] = defaultdict(list)
    for r in results:
        by_task[r["task_id"]].append(r)
    tasks = []
    for task_id, runs in by_task.items():
        costs = [r["cost_usd"] for r in runs if r.get("cost_usd") is not None]
        tasks.append({
            "task_id": task_id,
            "runs": len(runs),
            "passed": sum(r["passed"] for r in runs),
            "success_rate": round(sum(r["passed"] for r in runs) / len(runs), 4),
            "avg_steps": _mean([r["steps"] for r in runs]),
            "avg_tokens": _mean([(r.get("usage") or {}).get("total_tokens") or 0 for r in runs]),
            "avg_cost_usd": _mean(costs),
            "avg_wall_s": _mean([r["wall_s"] for r in runs]),
            "failures": [r["error"] or "; ".join(c["detail"] for c in r["checks"] if not c["passed"])
                         for r in runs if not r["passed"]],
        })
    costs = [r["cost_usd"] for r in results if r.get("cost_usd") is not None]
    models = sorted({r.get("model") or "unknown" for r in results})
    return {
        "model": ", ".join(models),
        "tasks": len(by_task),
        "runs": len(results),
        "passed": sum(r["passed"] for r in results),
        # Mean of per-task rates, so a task run more often doesn't weigh more.
        "success_rate": round(statistics.fmean(t["success_rate"] for t in tasks), 4) if tasks else 0.0,
        "avg_steps": _mean([r["steps"] for r in results]),
        "avg_cost_usd": _mean(costs),
        "total_cost_usd": round(sum(costs), 4) if costs else None,
        "median_wall_s": round(statistics.median(r["wall_s"] for r in results), 2) if results else None,
        "per_task": sorted(tasks, key=lambda t: t["task_id"]),
    }


def _money(v: float | None) -> str:
    return "n/a" if v is None else f"${v:.4f}" if v < 0.01 else f"${v:.2f}"


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v * 100:.0f}%"


def markdown(summary: dict[str, Any], label: str | None = None) -> str:
    title = f"**{summary['model']}**" + (f" ({label})" if label else "")
    lines = [
        f"{title}: {_pct(summary['success_rate'])} success over {summary['tasks']} tasks "
        f"x {summary['runs'] // max(summary['tasks'], 1)} runs; "
        f"avg {summary['avg_steps']} steps, {_money(summary['avg_cost_usd'])} per run, "
        f"{_money(summary['total_cost_usd'])} total, median {summary['median_wall_s']}s.",
        "",
        "| Task | Success | Avg steps | Avg tokens | Avg cost | Avg time |",
        "|---|---|---|---|---|---|",
    ]
    for t in summary["per_task"]:
        tokens = f"{t['avg_tokens']:,.0f}" if t["avg_tokens"] is not None else "n/a"
        lines.append(f"| `{t['task_id']}` | {t['passed']}/{t['runs']} | {t['avg_steps']} | {tokens} | "
                     f"{_money(t['avg_cost_usd'])} | {t['avg_wall_s']}s |")
    failures = [(t["task_id"], f) for t in summary["per_task"] for f in t["failures"]]
    if failures:
        lines += ["", "Failures:", ""]
        lines += [f"- `{task}`: {reason[:200]}" for task, reason in failures]
    return "\n".join(lines) + "\n"


def git_commit(cwd: Path) -> str:
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=cwd, capture_output=True, text=True, timeout=5)
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=cwd, capture_output=True, text=True, timeout=5)
        if sha.returncode != 0:
            return ""
        return sha.stdout.strip() + ("+dirty" if dirty.stdout.strip() else "")
    except (OSError, subprocess.SubprocessError):
        return ""


def append_history(summary: dict[str, Any], label: str | None, history: Path = HISTORY_FILE) -> None:
    history.parent.mkdir(parents=True, exist_ok=True)
    new = not history.exists()
    with open(history, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=HISTORY_FIELDS)
        if new:
            w.writeheader()
        w.writerow({
            "date": datetime.now().isoformat(timespec="minutes"),
            "label": label or "",
            "model": summary["model"],
            "commit": git_commit(Path(__file__).parent),
            **{k: summary[k] for k in HISTORY_FIELDS if k in summary},
        })


def write_run_reports(run_dir: Path, results: list[dict[str, Any]], label: str | None) -> dict[str, Any]:
    summary = summarize(results)
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "summary.json").write_text(json.dumps({"label": label, **summary}, indent=2), encoding="utf-8")
    (run_dir / "summary.md").write_text(markdown(summary, label), encoding="utf-8")
    return summary


def update_readme(readme: Path, summary: dict[str, Any], label: str | None) -> bool:
    """Replace the block between the eval markers in the README. False if there are no markers."""
    text = readme.read_text(encoding="utf-8")
    pattern = re.compile(re.escape(README_START) + r".*?" + re.escape(README_END), re.S)
    if not pattern.search(text):
        return False
    block = f"{README_START}\n{markdown(summary, label)}{README_END}"
    readme.write_text(pattern.sub(lambda _: block, text), encoding="utf-8")
    return True
