"""Saved tasks and their schedule, search inside chats, and the activity log."""

from datetime import datetime, timedelta

import pytest
from pydantic import ValidationError

from steadesk.sessions import saved
from steadesk.sessions.saved import SavedTaskInput, SavedTasks, Schedule
from steadesk.sessions.store import SessionStore


def test_next_run():
    weekdays = Schedule(days=[4, 0, 0], time="09:00")
    assert weekdays.days == [0, 4]
    friday = datetime(2026, 12, 18, 8, 59)
    assert weekdays.next_after(friday) == datetime(2026, 12, 18, 9, 0)
    assert weekdays.next_after(friday + timedelta(minutes=1)) == datetime(2026, 12, 21, 9, 0)
    assert Schedule(days=[4], time="09:00").next_after(datetime(2026, 12, 18, 9)) == datetime(2026, 12, 25, 9)
    for bad in ({"days": [], "time": "09:00"}, {"days": [7], "time": "09:00"}, {"days": [1], "time": "24:00"}):
        with pytest.raises(ValidationError):
            Schedule(**bad)


def test_a_due_task_moves_on_once_it_is_dealt_with(tmp_path, monkeypatch):
    now = [datetime(2026, 12, 18, 8, 0)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now[0]

    monkeypatch.setattr(saved, "datetime", Clock)
    tasks = SavedTasks(tmp_path / "saved.json")
    task = tasks.add(SavedTaskInput(title="Tidy", query="tidy up", schedule=Schedule(days=list(range(7)), time="09:00")))
    assert task.next_run == datetime(2026, 12, 18, 9)
    tasks.settle(task.id, "started")  # by hand, before it was due
    assert tasks.list()[0].next_run == datetime(2026, 12, 18, 9)

    now[0] = datetime(2026, 12, 18, 12, 0)
    late = tasks.settle(task.id, "missed")
    assert late.missed == datetime(2026, 12, 18, 9) and late.next_run == datetime(2026, 12, 19, 9)
    assert tasks.settle(task.id, "skipped").missed is None
    changed = tasks.change(task.id, SavedTaskInput(title="Tidy", query="tidy"))
    assert changed.next_run is None
    tasks.remove(task.id)
    assert tasks.list() == []
    with pytest.raises(KeyError):
        tasks.settle(task.id, "started")


def test_search_and_activity(tmp_path):
    store = SessionStore(tmp_path)
    for i, word in enumerate(("Rechnung", "holiday")):
        store.create(f"s{i}", f"chat {i}")
        store.append(f"s{i}", {"type": "user", "content": "please " * 10 + f"find the {word} from May", "timestamp": f"2026-01-0{i + 1}"})
        store.append(f"s{i}", {"type": "step", "action": {"name": "shell", "params": {}}, "observation": "secretword",
                               "tier": "write", "timestamp": f"2026-01-0{i + 1}T1"})
        store.append(f"s{i}", {"type": "approval", "approval": {"decision": "deny"}, "timestamp": f"2026-01-0{i + 1}T0"})
    [hit] = store.search("RECHNUNG")
    assert hit["id"] == "s0" and "Rechnung from May" in hit["snippet"] and hit["snippet"].startswith("…")
    assert store.search("secretword") == []
    rows = store.activity()
    assert [(r["session_id"], r["type"]) for r in rows] == [("s1", "step"), ("s1", "approval"), ("s0", "step"), ("s0", "approval")]
    assert rows[0]["tier"] == "write" and len(store.activity(limit=1)) == 1
