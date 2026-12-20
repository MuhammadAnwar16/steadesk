import asyncio
from uuid import uuid4
from datetime import datetime
from dotenv import load_dotenv
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, HTTPException

from steadesk.orchestrator.core import Agent
from steadesk.orchestrator.frames import FrameRecorder
from steadesk.llms.factory import build_runtime_llm
from steadesk.api.models import (
    StartTaskRequest, StartTaskResponse, AgentStepModel, AgentActionModel, TaskUpdateFrame, ApprovalDecisionRequest,
    TaskMessageRequest,
)
from steadesk.api.state import store
from steadesk.auth.api_keys import ENV_FILE
from steadesk.orchestrator.changes import ChangeLog
from steadesk.sessions import session_store
from steadesk.sessions.history import history_from_transcript
from steadesk.api import app as app_module
from steadesk.safety.approvals import ApprovalGate, ApprovalRequest, Decision

load_dotenv(ENV_FILE)  # also holds client IDs for connectors

router = APIRouter()

APPROVAL_TIMEOUT_S = 10 * 60


def _broadcast(task, frame: dict) -> None:
    for q in list(task.queues):
        q.put_nowait(frame)


def _paused_frame(task) -> dict:
    return TaskUpdateFrame(task_id=task.task_id, type="paused", status="running",
                           paused=task.control.paused, reason=task.control.reason).model_dump()


def _make_approver(task_id: str):
    """Approver that asks the desktop app over the task WebSocket and waits for its answer."""

    async def approver(request: ApprovalRequest) -> Decision:
        task = store.get(task_id)
        if task is None or task.stop_event.is_set():
            return "deny"
        payload = request.to_frame()
        frame = TaskUpdateFrame(task_id=task_id, type="approval_request", status="running", approval=payload).model_dump()
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        task.pending_approvals[request.id] = (frame, future, request)
        _broadcast(task, frame)
        try:
            decision = await asyncio.wait_for(asyncio.shield(future), timeout=APPROVAL_TIMEOUT_S)
        except asyncio.TimeoutError:
            decision = "expired"
        finally:
            task.pending_approvals.pop(request.id, None)
        session_store.append(task.session_id, {
            "type": "approval",
            "approval": {"id": request.id, "tool": request.tool, "reason": request.verdict.reason, "decision": decision,
                         "summary": request.text or request.verdict.summary},
            "timestamp": datetime.now().isoformat(),
        })
        _broadcast(task, TaskUpdateFrame(
            task_id=task_id, type="approval_resolved", status="running",
            approval={"id": request.id, "decision": decision, **({"text": request.text} if request.text else {})},
        ).model_dump())
        return decision

    return approver


async def _run_agent(task_id: str, session_id: str, query: str, model: str | None, history: list[tuple[str, str]],
                     trust_mode: bool = False, budget_usd: float | None = None,
                     plan_first: bool = False, attachments: list[str] | None = None) -> None:
    """Runs Agent.invoke() as an async task — notifies WebSocket clients via asyncio queues."""
    task = store.get(task_id)
    if not task:
        return

    task.status = "running"
    loop = asyncio.get_event_loop()

    def delta_callback(delta: str) -> None:
        """Called from LLM worker thread for each streamed text chunk."""
        frame = TaskUpdateFrame(task_id=task_id, type="delta", status="running", delta=delta).model_dump()
        for q in list(task.queues):
            loop.call_soon_threadsafe(q.put_nowait, frame)

    def step_callback(raw: dict) -> None:
        step_num = len(task.steps) + 1
        action_raw = raw.get("action")
        step = AgentStepModel(
            id=str(uuid4()),
            stepNumber=step_num,
            thought=raw.get("thought"),
            action=AgentActionModel(**action_raw) if action_raw else None,
            observation=raw.get("observation"),
            isError=raw.get("isError", False),
            tier=raw.get("tier"),
            frame=raw.get("frame"),
        )
        task.steps.append(step.model_dump())
        frame = TaskUpdateFrame(task_id=task_id, type="step", status="running", step=step).model_dump()
        for q in task.queues:
            q.put_nowait(frame)

        # Persist step to transcript
        session_store.append(session_id, {
            "type": "step",
            "stepNumber": step.stepNumber,
            "thought": step.thought,
            "action": step.action.model_dump() if step.action else None,
            "observation": step.observation,
            "isError": step.isError,
            "tier": step.tier,
            "frame": step.frame,
            "timestamp": datetime.now().isoformat(),
        })

    task.control.on_change = lambda paused, reason: _broadcast(task, _paused_frame(task))

    def usage_callback(usage: dict) -> None:
        task.usage = usage
        _broadcast(task, TaskUpdateFrame(task_id=task_id, type="usage", status="running", usage=usage).model_dump())

    try:
        runtime = build_runtime_llm(model_override=model, default_provider="anthropic")
        gate = ApprovalGate(approver=_make_approver(task_id), trust_mode=trust_mode,
                            session_allow=store.session_allow(session_id))
        agent = Agent(llm=runtime.llm, auto_minimize=False, mcp_manager=app_module.mcp_manager, approval_gate=gate)
        recorder = FrameRecorder(session_store.frames_dir(session_id), prefix=task_id,
                                 capture=agent.desktop.scale_image)
        agent.desktop.change_log = ChangeLog(session_store.base_dir, session_id, task_id)
        result = await agent.invoke(
            query,
            start_time=datetime.now(),
            step_callback=step_callback,
            control=task.control,
            delta_callback=delta_callback,
            history=history,
            budget_usd=budget_usd,
            usage_callback=usage_callback,
            frame_recorder=recorder,
            plan_first=plan_first,
            attachments=attachments,
        )
        task.usage = result.usage or task.usage

        if result.is_done:
            task.status = "done"
            task.result = result.content
            session_store.append(session_id, {
                "type": "result",
                "content": result.content,
                "usage": task.usage,
                "timestamp": datetime.now().isoformat(),
            })
            session_store.update(session_id, status="done", preview=result.content[:100] if result.content else None)
        else:
            task.status = "failed"
            task.error = result.error
            session_store.append(session_id, {
                "type": "error",
                "content": result.error,
                "usage": task.usage,
                "timestamp": datetime.now().isoformat(),
            })
            session_store.update(session_id, status="failed")

    except Exception as e:
        task.status = "failed"
        task.error = str(e)
        session_store.append(session_id, {
            "type": "error",
            "content": str(e),
            "timestamp": datetime.now().isoformat(),
        })
        session_store.update(session_id, status="failed")

    finally:
        session_store.add_usage(session_id, task.usage)
        final_frame = TaskUpdateFrame(
            task_id=task_id,
            type="done",
            status=task.status,
            result=task.result,
            error=task.error,
            usage=task.usage,
        ).model_dump()
        for q in task.queues:
            q.put_nowait(final_frame)
            # Sentinel so WS handler knows to close
            q.put_nowait(None)


@router.post("/api/tasks", response_model=StartTaskResponse)
async def start_task(req: StartTaskRequest):
    task_id = str(uuid4())
    session_id = req.session_id or str(uuid4())

    # Earlier turns of this chat (read before appending the new user message)
    history = history_from_transcript(session_store.load_transcript(req.session_id)) if req.session_id else []

    # Create or update session
    if not req.session_id:
        session_store.create(session_id, req.query, model=req.model)
    else:
        session_store.update(session_id, status="running")

    # Persist user message to transcript
    session_store.append(session_id, {
        "type": "user",
        "content": req.query,
        "attachments": req.attachments,
        "task_id": task_id,
        "timestamp": datetime.now().isoformat(),
    })

    store.create(task_id, req.query).session_id = session_id
    asyncio.create_task(_run_agent(task_id, session_id, req.query, req.model, history, req.trust_mode, req.budget_usd,
                                   req.plan_first, req.attachments))
    return StartTaskResponse(task_id=task_id, session_id=session_id)


@router.delete("/api/tasks/{task_id}", status_code=204)
async def stop_task(task_id: str):
    task = store.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    task.stop_event.set()
    # Anything waiting for the user's answer is denied so the agent can wind down.
    for _, future, _ in list(task.pending_approvals.values()):
        if not future.done():
            future.set_result("deny")


def _running(task_id: str):
    task = store.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.status in ("done", "failed"):
        raise HTTPException(status_code=409, detail="Task has already finished")
    return task


@router.post("/api/tasks/{task_id}/pause", status_code=204)
async def pause_task(task_id: str):
    """Hold the agent before its next action. Answers to approvals still count."""
    _running(task_id).control.pause()


@router.post("/api/tasks/{task_id}/resume", status_code=204)
async def resume_task(task_id: str):
    _running(task_id).control.resume()


@router.post("/api/tasks/{task_id}/messages", status_code=204)
async def message_task(task_id: str, body: TaskMessageRequest):
    """Tell the running agent something; it reads it before its next step."""
    task = _running(task_id)
    if not (text := body.text.strip()):
        raise HTTPException(status_code=400, detail="The message is empty")
    if task.control.closed:
        raise HTTPException(status_code=409, detail="Task has already finished")
    task.control.messages.append(text)
    session_store.append(task.session_id, {"type": "message", "content": text, "timestamp": datetime.now().isoformat()})
    _broadcast(task, TaskUpdateFrame(task_id=task_id, type="message", status="running", message=text).model_dump())


@router.post("/api/tasks/{task_id}/approvals/{approval_id}", status_code=204)
async def resolve_approval(task_id: str, approval_id: str, body: ApprovalDecisionRequest):
    task = store.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    pending = task.pending_approvals.get(approval_id)
    if pending is None:
        raise HTTPException(status_code=409, detail="Approval already resolved or unknown")
    _, future, request = pending
    if future.done():
        raise HTTPException(status_code=409, detail="Approval already resolved")
    if body.decision == "approve" and body.text and body.text.strip():
        request.text = body.text.strip()
    future.set_result(body.decision)


@router.websocket("/api/ws/{task_id}")
async def task_websocket(websocket: WebSocket, task_id: str):
    await websocket.accept()

    task = store.get(task_id)
    if not task:
        await websocket.close(code=4004)
        return

    queue: asyncio.Queue = asyncio.Queue()
    # Replay anything that happened before this socket attached (the frontend connects
    # only after POST /api/tasks returns, so early steps — or the whole task — can be missed).
    for step in task.steps:
        queue.put_nowait(TaskUpdateFrame(task_id=task_id, type="step", status="running", step=step).model_dump())
    if task.status in ("done", "failed"):
        queue.put_nowait(TaskUpdateFrame(task_id=task_id, type="done", status=task.status, result=task.result,
                                         error=task.error, usage=task.usage).model_dump())
        queue.put_nowait(None)
    else:
        if task.usage:
            queue.put_nowait(TaskUpdateFrame(task_id=task_id, type="usage", status="running", usage=task.usage).model_dump())
        if task.control.paused:
            queue.put_nowait(_paused_frame(task))
        # Requests still waiting for an answer (e.g. the app reconnected mid-task).
        for frame, future, _ in list(task.pending_approvals.values()):
            if not future.done():
                queue.put_nowait(frame)
        task.queues.append(queue)

    try:
        while True:
            frame = await queue.get()
            if frame is None:
                break
            await websocket.send_json(frame)
    except WebSocketDisconnect:
        pass
    finally:
        if queue in task.queues:
            task.queues.remove(queue)
        try:
            await websocket.close()
        except RuntimeError:
            pass  # already closed by the client
