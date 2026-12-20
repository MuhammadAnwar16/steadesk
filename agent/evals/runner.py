"""Runs one eval task once: fresh temp folder, setup, the real agent, then checks."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from evals.checks import run_checks
from evals.setup_steps import run_setup
from evals.spec import EvalTask
from steadesk.logs.setup import FORMAT
from steadesk.safety.approvals import ApprovalGate, ApprovalRequest, Decision

EVAL_INSTRUCTIONS = (
    "You are running an automated evaluation. Nobody will answer questions: do the task "
    "without asking for confirmation, then call the done tool with a short answer.\n"
    "Work only inside this folder and do not touch anything outside it: {workdir}"
)


@dataclass
class RunResult:
    task_id: str
    run: int
    model: str | None
    passed: bool
    checks: list[dict[str, Any]]
    answer: str | None
    error: str | None
    steps: int
    wall_s: float
    usage: dict[str, Any] | None
    cost_usd: float | None
    timed_out: bool = False
    approvals: list[str] = field(default_factory=list)   # write actions the harness approved
    log: str | None = None
    started_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class _Approver:
    """Approves write-tier actions (and records them) or asks on the terminal.

    Blocked actions never reach an approver: the gate refuses them first.
    """

    def __init__(self, mode: str):
        self.mode = mode
        self.approved: list[str] = []

    async def __call__(self, request: ApprovalRequest) -> Decision:
        summary = f"{request.tool}: {request.verdict.summary or request.args}"
        if self.mode == "ask":
            out = sys.__stdout__
            out.write(f"\n  [approve?] {summary}\n  reason: {request.verdict.reason}\n  [y/N] ")
            out.flush()
            reply = await asyncio.to_thread(sys.__stdin__.readline)
            if reply.strip().lower() not in ("y", "yes"):
                return "deny"
        self.approved.append(summary[:300])
        return "approve"


@contextlib.contextmanager
def _capture_output(log_path: Path | None):
    """Send the agent's debug log (and any stray prints) to a file instead of the console."""
    if log_path is None:
        yield
        return
    log_path.parent.mkdir(parents=True, exist_ok=True)
    steadesk_log = logging.getLogger("steadesk")
    previous_level = steadesk_log.level
    with open(log_path, "w", encoding="utf-8") as f, contextlib.redirect_stdout(f), contextlib.redirect_stderr(f):
        handler = logging.StreamHandler(f)
        handler.setFormatter(logging.Formatter(FORMAT, datefmt="%H:%M:%S"))
        steadesk_log.addHandler(handler)
        steadesk_log.setLevel(logging.DEBUG)
        try:
            yield
        finally:
            steadesk_log.removeHandler(handler)
            steadesk_log.setLevel(previous_level)


def _make_workdir(task: EvalTask) -> Path:
    # resolve(): macOS temp lives behind a /var -> /private/var symlink; give the agent the real path.
    return Path(tempfile.mkdtemp(prefix=f"steadesk-eval-{task.id}-")).resolve()


async def run_once(
    task: EvalTask,
    llm_factory: Callable[[], Any],
    run_index: int = 1,
    *,
    budget_usd: float | None = None,
    approve: str = "auto",
    keep_workdir: bool = False,
    log_path: Path | None = None,
    agent_factory: Callable[..., Any] | None = None,
) -> RunResult:
    if agent_factory is None:
        from steadesk.orchestrator.core import Agent as agent_factory

    started = datetime.now().isoformat(timespec="seconds")
    workdir = _make_workdir(task)
    approver = _Approver(approve)
    answer = error = None
    steps = 0
    usage = None
    timed_out = False
    t0 = time.monotonic()
    llm = None
    try:
        run_setup(workdir, task.setup)
        llm = llm_factory()
        agent = agent_factory(
            llm=llm,
            instructions=[EVAL_INSTRUCTIONS.replace("{workdir}", str(workdir))],
            approval_gate=ApprovalGate(approver=approver),
            max_steps=task.max_steps,
        )
        stop = threading.Event()
        with _capture_output(log_path):
            job = asyncio.ensure_future(agent.invoke(task.render_prompt(workdir), stop_event=stop, budget_usd=budget_usd))
            try:
                result = await asyncio.wait_for(asyncio.shield(job), timeout=task.timeout_s)
            except asyncio.TimeoutError:
                timed_out = True
                stop.set()   # the loop checks it between steps
                try:
                    result = await asyncio.wait_for(job, timeout=30)
                except asyncio.TimeoutError:
                    job.cancel()
                    result = None
        if result is not None:
            answer, steps, usage = result.content, result.steps, result.usage
            error = None if result.is_done else result.error
        if timed_out:
            error = f"timed out after {task.timeout_s}s" + (f" ({error})" if error and error != "stopped" else "")
        checks = run_checks(workdir, answer, task.checks)
        passed = not timed_out and result is not None and result.is_done and all(c["passed"] for c in checks)
    except Exception as exc:   # setup or LLM construction failed
        error = f"{type(exc).__name__}: {exc}"
        checks, passed = [], False
        usage = usage or (agent.usage.to_dict() if "agent" in locals() and getattr(agent, "usage", None) else None)
    finally:
        if not keep_workdir:
            shutil.rmtree(workdir, ignore_errors=True)

    return RunResult(
        task_id=task.id,
        run=run_index,
        model=getattr(llm, "model_name", None),
        passed=passed,
        checks=checks,
        answer=answer,
        error=error,
        steps=steps,
        wall_s=round(time.monotonic() - t0, 2),
        usage=usage,
        cost_usd=(usage or {}).get("cost_usd"),
        timed_out=timed_out,
        approvals=approver.approved,
        log=str(log_path) if log_path else None,
        started_at=started,
    )
