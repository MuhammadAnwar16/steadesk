"""Tasks the user saved to run again, by hand or on a schedule.

The backend only remembers them and works out when they are due. The app starts
them, while it is open, like any other task: with approvals, never in trust mode.
"""

from __future__ import annotations

import json
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator

from steadesk.auth.llm_config import DATA_ROOT
from steadesk.safety.files import write_private


class Schedule(BaseModel):
    days: list[int] = Field(min_length=1, max_length=7)  # 0 = Monday
    time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")

    @field_validator("days")
    @classmethod
    def _days(cls, days: list[int]) -> list[int]:
        if any(d not in range(7) for d in days):
            raise ValueError("Days go from 0 (Monday) to 6 (Sunday).")
        return sorted(set(days))

    def next_after(self, moment: datetime) -> datetime:
        at = time.fromisoformat(self.time)
        for ahead in range(8):
            day = moment.date() + timedelta(days=ahead)
            candidate = datetime.combine(day, at)
            if day.weekday() in self.days and candidate > moment:
                return candidate
        raise AssertionError("a week holds every weekday")


class SavedTaskInput(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    query: str = Field(min_length=1, max_length=20_000)
    schedule: Schedule | None = None


class SavedTask(SavedTaskInput):
    id: str = Field(default_factory=lambda: uuid4().hex)
    # Local times without a zone, so "every day at 9:00" stays 9:00 when clocks change
    next_run: datetime | None = None
    last_run: datetime | None = None
    missed: datetime | None = None  # was due while the app was closed or busy


class SavedTasks:
    def __init__(self, file: Path):
        self.file = file

    def list(self) -> list[SavedTask]:
        if not self.file.exists():
            return []
        return [SavedTask.model_validate(t) for t in json.loads(self.file.read_text("utf-8"))]

    def _save(self, tasks: list[SavedTask]) -> None:
        write_private(self.file, json.dumps([t.model_dump(mode="json") for t in tasks], indent=2), private_dir=False)

    def add(self, data: SavedTaskInput) -> SavedTask:
        task = SavedTask(**data.model_dump())
        _plan(task)
        self._save([*self.list(), task])
        return task

    def change(self, task_id: str, data: SavedTaskInput) -> SavedTask:
        def fn(task: SavedTask) -> None:
            moved = task.schedule != data.schedule
            task.title, task.query, task.schedule = data.title, data.query, data.schedule
            if moved:
                task.missed = None
                _plan(task)

        return self._update(task_id, fn)

    def settle(self, task_id: str, outcome: Literal["started", "missed", "skipped"]) -> SavedTask:
        """The app dealt with a due task (or ran one by hand): work out the next time."""
        def fn(task: SavedTask) -> None:
            task.missed = task.next_run if outcome == "missed" else None
            if outcome == "started":
                task.last_run = datetime.now()
            if task.next_run and task.next_run <= datetime.now():
                _plan(task)

        return self._update(task_id, fn)

    def remove(self, task_id: str) -> None:
        self._save([t for t in self.list() if t.id != task_id])

    def _update(self, task_id: str, fn) -> SavedTask:
        tasks = self.list()
        task = next((t for t in tasks if t.id == task_id), None)
        if task is None:
            raise KeyError(task_id)
        fn(task)
        self._save(tasks)
        return task


def _plan(task: SavedTask) -> None:
    task.next_run = task.schedule.next_after(datetime.now()) if task.schedule else None


saved_tasks = SavedTasks(DATA_ROOT / ".sessions" / "saved_tasks.json")
