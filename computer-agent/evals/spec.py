"""Eval task format: one YAML file per task in ``evals/tasks/``.

    id: files-create-note            # unique, kebab-case; defaults to the file name
    title: Create a note
    category: files                  # files | shell | excel | web | desktop
    platforms: [any]                 # any | macos | windows
    tags: [easy]
    max_steps: 12
    timeout_s: 240
    setup:                           # runs in a fresh temp folder before the agent starts
      - write_file: {path: notes/a.txt, content: "hello"}
    prompt: >
      In the folder {workdir}, ...  # {workdir} becomes the temp folder's absolute path
    checks:                          # all must pass
      - file_contains: {path: hello.txt, text: Hello}

Setup steps are in ``evals/setup_steps.py``, checks in ``evals/checks.py``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

TASKS_DIR = Path(__file__).parent / "tasks"
Category = Literal["files", "shell", "excel", "web", "desktop"]
PlatformName = Literal["any", "macos", "windows"]


def _single_key(item: Any, kind: str) -> tuple[str, Any]:
    if not isinstance(item, dict) or len(item) != 1:
        raise ValueError(f"each {kind} must be a mapping with exactly one key, got {item!r}")
    return next(iter(item.items()))


class EvalTask(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,63}$")
    title: str
    category: Category
    platforms: list[PlatformName] = ["any"]
    tags: list[str] = []
    max_steps: int = Field(default=15, ge=1, le=100)
    timeout_s: int = Field(default=300, ge=10, le=3600)
    setup: list[dict[str, Any]] = []
    prompt: str
    checks: list[dict[str, Any]] = Field(min_length=1)
    source: str | None = None   # file the task came from

    @field_validator("prompt")
    @classmethod
    def _prompt_names_workdir(cls, v: str) -> str:
        if "{workdir}" not in v:
            raise ValueError("prompt must mention {workdir} so the agent works in the temp folder")
        return v.strip()

    @model_validator(mode="after")
    def _known_steps(self) -> "EvalTask":
        from evals.checks import CHECKS
        from evals.setup_steps import SETUP_STEPS

        for item in self.setup:
            name, _ = _single_key(item, "setup step")
            if name not in SETUP_STEPS:
                raise ValueError(f"unknown setup step {name!r} (known: {', '.join(sorted(SETUP_STEPS))})")
        for item in self.checks:
            name, _ = _single_key(item, "check")
            if name not in CHECKS:
                raise ValueError(f"unknown check {name!r} (known: {', '.join(sorted(CHECKS))})")
        return self

    def runs_on(self, platform: str) -> bool:
        return "any" in self.platforms or platform in self.platforms

    def render_prompt(self, workdir: Path) -> str:
        return self.prompt.replace("{workdir}", str(workdir))


def load_task(path: Path) -> EvalTask:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    data.setdefault("id", path.stem)
    data["source"] = path.name
    return EvalTask.model_validate(data)


def load_tasks(directory: Path = TASKS_DIR) -> list[EvalTask]:
    tasks = [load_task(p) for p in sorted(directory.glob("*.yaml"))]
    seen: set[str] = set()
    for t in tasks:
        if t.id in seen:
            raise ValueError(f"duplicate task id {t.id!r}")
        seen.add(t.id)
    return tasks


def select_tasks(tasks: list[EvalTask], patterns: list[str] | None = None, categories: list[str] | None = None,
                 platform: str | None = None, include_desktop: bool = False) -> list[EvalTask]:
    """Filter by glob-like id patterns (``excel-*``), category and platform.

    Desktop tasks move the real mouse and keyboard, so they run only when asked for.
    """
    def matches(task: EvalTask) -> bool:
        if not patterns:
            return True
        return any(re.fullmatch(re.escape(p).replace(r"\*", ".*"), task.id) for p in patterns)

    picked = [t for t in tasks if matches(t)]
    if categories:
        picked = [t for t in picked if t.category in categories]
    if platform:
        picked = [t for t in picked if t.runs_on(platform)]
    if not include_desktop and not (categories and "desktop" in categories):
        picked = [t for t in picked if t.category != "desktop"]
    return picked
