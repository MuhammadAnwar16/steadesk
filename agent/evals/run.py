"""Run the eval suite against a real model.

    uv run python -m evals.run --list
    uv run python -m evals.run --model claude-sonnet-5-5 --repeat 3
    uv run python -m evals.run --model claude-haiku-5-5 --tasks "files-*" --budget 0.25 --label "baseline"

Every run makes real API calls and is billed to your key. Results go to
``evals/results/<time>-<model>/`` (per-run JSONL + logs + summary.md), and one
line per invocation is appended to ``evals/results/history.csv``.

Write-tier actions are approved automatically inside each task's temp folder
(``--approve ask`` to confirm each one); blocked actions never run.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

from evals.report import RESULTS_DIR, append_history, markdown, update_readme, write_run_reports
from evals.runner import run_once
from evals.spec import load_tasks, select_tasks

REPO_ROOT = Path(__file__).resolve().parent.parent


def current_platform() -> str:
    return {"darwin": "macos", "win32": "windows"}.get(sys.platform, sys.platform)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m evals.run", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", help="model id (default: your configured model)")
    p.add_argument("--repeat", type=int, default=1, help="runs per task (default 1; use 3 for numbers you publish)")
    p.add_argument("--tasks", help="comma-separated task ids or globs, e.g. 'files-*,excel-total'")
    p.add_argument("--category", help="comma-separated categories: files, shell, excel, web, desktop")
    p.add_argument("--include-desktop", action="store_true", help="also run tasks that move the real mouse/keyboard")
    p.add_argument("--budget", type=float, help="stop any single run once it has cost this many dollars")
    p.add_argument("--max-total", type=float, help="stop the whole suite once it has cost this many dollars")
    p.add_argument("--approve", choices=["auto", "ask"], default="auto")
    p.add_argument("--label", help="short note saved with the results, e.g. 'screenshots 1280px'")
    p.add_argument("--keep", action="store_true", help="keep each run's temp folder for inspection")
    p.add_argument("--update-readme", action="store_true", help="write the summary into README.md between the eval markers")
    p.add_argument("--list", action="store_true", help="list matching tasks and exit")
    p.add_argument("--yes", "-y", action="store_true", help="don't ask before spending API credits")
    return p.parse_args(argv)


def _split(value: str | None) -> list[str] | None:
    return [v.strip() for v in value.split(",") if v.strip()] if value else None


async def main_async(args: argparse.Namespace) -> int:
    platform = current_platform()
    tasks = select_tasks(load_tasks(), _split(args.tasks), _split(args.category), platform, args.include_desktop)
    if not tasks:
        print("No tasks match.")
        return 1
    if args.list:
        for t in tasks:
            print(f"{t.id:32} {t.category:8} {','.join(t.platforms):14} {t.title}")
        print(f"\n{len(tasks)} tasks")
        return 0

    from steadesk.llms.factory import build_runtime_llm
    import steadesk.logs.logger as session_logger

    runtime = build_runtime_llm(model_override=args.model, default_provider="anthropic")
    model = runtime.llm.model_name
    total_runs = len(tasks) * args.repeat
    print(f"{len(tasks)} tasks x {args.repeat} = {total_runs} runs on {model} ({platform}).")
    if args.budget:
        print(f"Each run stops at ${args.budget:.2f}.")
    if not args.yes:
        if not sys.stdin.isatty():
            print("Refusing to spend API credits without --yes when not interactive.")
            return 2
        if input("This makes real, billed API calls. Continue? [y/N] ").strip().lower() not in ("y", "yes"):
            return 2

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = RESULTS_DIR / f"{stamp}-{model}"
    run_dir.mkdir(parents=True, exist_ok=True)
    session_logger.LOGS_DIR = run_dir / "session-logs"   # keep eval transcripts out of LOGS/
    results: list[dict] = []
    spent = 0.0
    with open(run_dir / "runs.jsonl", "w", encoding="utf-8") as out:
        for t in tasks:
            for i in range(1, args.repeat + 1):
                if args.max_total and spent >= args.max_total:
                    print(f"Stopping: suite spend ${spent:.2f} reached --max-total ${args.max_total:.2f}.")
                    break
                print(f"[{len(results) + 1}/{total_runs}] {t.id} #{i} ... ", end="", flush=True)
                r = await run_once(
                    t, lambda: build_runtime_llm(model_override=model, default_provider="anthropic").llm, i,
                    budget_usd=args.budget, approve=args.approve, keep_workdir=args.keep,
                    log_path=run_dir / "logs" / f"{t.id}-{i}.log",
                )
                results.append(r.to_dict())
                out.write(json.dumps(r.to_dict()) + "\n")
                out.flush()
                spent += r.cost_usd or 0.0
                cost = f"${r.cost_usd:.3f}" if r.cost_usd is not None else "cost n/a"
                why = "" if r.passed else f"  ({(r.error or next((c['detail'] for c in r.checks if not c['passed']), ''))[:90]})"
                print(f"{'PASS' if r.passed else 'FAIL'}  {r.steps} steps  {cost}  {r.wall_s:.0f}s{why}")

    if not results:
        return 1
    summary = write_run_reports(run_dir, results, args.label)
    append_history(summary, args.label)
    print("\n" + markdown(summary, args.label))
    print(f"Saved to {run_dir}")
    if args.update_readme:
        ok = update_readme(REPO_ROOT / "README.md", summary, args.label)
        print("README updated." if ok else "README has no eval markers; not updated.")
    return 0


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(main_async(parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
