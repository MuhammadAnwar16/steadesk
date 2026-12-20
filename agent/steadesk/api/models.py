from typing import Any, Literal

from pydantic import BaseModel, Field


class StartTaskRequest(BaseModel):
    query: str
    model: str | None = None
    session_id: str | None = None  # If set, append to existing session; else create new
    trust_mode: bool = False       # Auto-approve "write"-tier actions (blocked ones still never run)
    plan_first: bool = False       # Show a plan to edit or approve before doing anything
    attachments: list[str] = Field(default_factory=list, max_length=20)  # absolute paths
    budget_usd: float | None = Field(default=None, gt=0, le=1000)  # stop the task once it has cost this much


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["approve", "deny", "always"]
    text: str | None = Field(default=None, max_length=20_000)  # the plan as the user edited it


class TaskMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)


class StartTaskResponse(BaseModel):
    task_id: str
    session_id: str


class AgentActionModel(BaseModel):
    name: str
    params: dict


class AgentStepModel(BaseModel):
    id: str
    stepNumber: int
    thought: str | None = None
    action: AgentActionModel | None = None
    observation: str | None = None
    isError: bool = False
    tier: str | None = None    # "write" if it can change something, see steadesk.safety.policy
    frame: str | None = None   # file name of the step's screen, for replay


class TaskUpdateFrame(BaseModel):
    task_id: str
    type: str = "step"   # "delta" | "step" | "usage" | "done" | "error" | "approval_request" | "approval_resolved" | "paused" | "message"
    status: str          # "running" | "done" | "failed"
    delta: str | None = None
    step: AgentStepModel | None = None
    result: str | None = None
    error: str | None = None
    approval: dict[str, Any] | None = None
    paused: bool | None = None
    message: str | None = None            # what the user wrote while the task was running
    reason: str | None = None             # why it paused, when the agent did it itself
    usage: dict[str, Any] | None = None   # running token / cost totals for the task
