"""Pause, resume, stop and messages for one running task.

The API sets these from request handlers; the agent loop checks them between
actions. Nothing here interrupts an action that has already started.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Callable

POLL_S = 0.1


class TaskControl:
    def __init__(self, stop_event: threading.Event | None = None,
                 on_change: Callable[[bool, str | None], None] | None = None):
        self.stop_event = stop_event or threading.Event()
        self.on_change = on_change
        self.paused = False
        self.reason: str | None = None
        self.messages: list[str] = []
        self.closed = False  # the agent won't read any more messages

    def pause(self, reason: str | None = None) -> None:
        if not self.paused and not self.stop_event.is_set():
            self.paused, self.reason = True, reason
            if self.on_change:
                self.on_change(True, reason)

    def resume(self) -> None:
        if self.paused:
            self.paused, self.reason = False, None
            if self.on_change:
                self.on_change(False, None)

    def close(self) -> bool:
        """Called when the agent wants to finish. False if the user wrote something it hasn't read."""
        self.closed = not self.messages
        return self.closed

    def take_messages(self) -> list[str]:
        """What the user wrote since the last look."""
        taken, self.messages = self.messages, []
        return taken

    async def wait_if_paused(self) -> bool:
        """Wait until resumed or stopped. True if there was a pause."""
        waited = False
        while self.paused and not self.stop_event.is_set():
            waited = True
            await asyncio.sleep(POLL_S)
        return waited
