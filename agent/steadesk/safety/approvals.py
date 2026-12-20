"""Approval requests for `write`-tier actions.

The agent loop calls an *approver* (an async callable) before running an action
the policy put in the `write` tier. The API's approver asks the desktop app over
the task WebSocket; the terminal CLI asks on stdin. With no approver, risky
actions are denied rather than run silently.
"""

from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal
from uuid import uuid4

from steadesk.safety.policy import Verdict

Decision = Literal["approve", "deny", "always", "expired"]


@dataclass
class ApprovalRequest:
    tool: str
    args: dict[str, Any]
    verdict: Verdict
    id: str = field(default_factory=lambda: uuid4().hex)
    # A plan comes back with the user's edits
    text: str | None = None

    def to_frame(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "tool": self.tool,
            "summary": self.verdict.summary or self.tool,
            "args": self.args,
            "reason": self.verdict.reason,
            "tier": self.verdict.tier,
            "changes": self.verdict.changes,
            # Without a key, "always allow" would have nothing to remember
            "can_always": bool(self.verdict.key),
        }


Approver = Callable[[ApprovalRequest], Awaitable[Decision]]


class ApprovalGate:
    """Applies the policy decision for one task: auto-run, ask, or refuse.

    `session_allow` is shared across the tasks of one chat so "always allow in this
    chat" carries over to follow-up messages.
    """

    def __init__(self, approver: Approver | None = None, trust_mode: bool = False,
                 session_allow: set[str] | None = None):
        self.approver = approver
        self.trust_mode = trust_mode
        self.session_allow = session_allow if session_allow is not None else set()
        self.asked = False  # the last check waited for the user

    async def check(self, tool: str, args: dict[str, Any], verdict: Verdict) -> tuple[bool, str]:
        """Return (allowed, message for the model when not allowed)."""
        self.asked = False
        if verdict.tier == "read":
            return True, ""
        if verdict.tier == "blocked":
            return False, f"[BLOCKED] Not permitted: {verdict.reason}. " + (
                verdict.hint or "Do not retry this; tell the user if it was needed.")
        if (self.trust_mode and not verdict.sensitive) or (verdict.key and verdict.key in self.session_allow):
            return True, ""
        if self.approver is None:
            return False, (f"[DENIED] This needs the user's approval ({verdict.reason}) and no one is available "
                           "to approve it. Do not retry; explain what you wanted to do.")
        self.asked = True
        decision = await self.approver(ApprovalRequest(tool=tool, args=args, verdict=verdict))
        if decision == "always":
            if verdict.key:
                self.session_allow.add(verdict.key)
            return True, ""
        if decision == "approve":
            return True, ""
        if decision == "expired":
            return False, "[DENIED] The approval request timed out. Do not retry; ask the user whether to proceed."
        return False, (f"[DENIED] The user declined: {verdict.summary or tool}. Do not retry it or work around it "
                       "with another command; continue without it or ask the user what they want.")


async def terminal_approver(request: ApprovalRequest) -> Decision:
    """Approver for the terminal CLI. Denies when stdin is not interactive."""
    if not sys.stdin or not sys.stdin.isatty():
        return "deny"
    print("\n⚠  Steadesk wants to run something that changes your system:")
    print(f"   {request.verdict.summary or request.tool}")
    print(f"   Reason: {request.verdict.reason}")
    answer = await asyncio.to_thread(input, "   Allow? [y]es / [n]o / [a]lways in this run: ")
    answer = answer.strip().lower()
    if answer in ("a", "always"):
        return "always"
    if answer in ("y", "yes"):
        return "approve"
    return "deny"
