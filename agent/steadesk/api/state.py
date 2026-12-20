import asyncio
import threading

from steadesk.safety.control import TaskControl
from dataclasses import dataclass, field
from typing import Any


@dataclass
class TaskState:
    task_id: str
    query: str
    status: str = "queued"          # queued | running | done | failed
    steps: list[dict] = field(default_factory=list)
    result: str | None = None
    error: str | None = None
    usage: dict | None = None        # latest UsageTracker.to_dict()
    queues: list[asyncio.Queue] = field(default_factory=list)
    control: TaskControl = field(default_factory=TaskControl)
    # approval id -> (request frame, future, request), resolved by POST /approvals/{id})
    pending_approvals: dict[str, tuple[dict, asyncio.Future, Any]] = field(default_factory=dict)
    session_id: str = ""

    @property
    def stop_event(self) -> threading.Event:
        return self.control.stop_event


class TaskStore:
    def __init__(self):
        self._tasks: dict[str, TaskState] = {}
        # session id -> policy keys the user chose "always allow in this chat" for
        self._session_allow: dict[str, set[str]] = {}

    def session_allow(self, session_id: str) -> set[str]:
        return self._session_allow.setdefault(session_id, set())

    def create(self, task_id: str, query: str) -> TaskState:
        task = TaskState(task_id=task_id, query=query)
        self._tasks[task_id] = task
        return task

    def get(self, task_id: str) -> TaskState | None:
        return self._tasks.get(task_id)

    def all(self) -> list[TaskState]:
        return list(self._tasks.values())


# Singleton — imported by routers
store = TaskStore()
