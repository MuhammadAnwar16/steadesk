import logging
from steadesk.orchestrator.tools.service import (
    desktop, files, shell, done, app, browser, web_search, web_fetch, excel, memory
)
from steadesk.orchestrator.registry.views import ToolResult
from steadesk.orchestrator.browser.controller import BrowserController
from steadesk.orchestrator.browser.config import BrowserConfig
from steadesk.orchestrator.attachments import describe
from steadesk.safety.approvals import ApprovalRequest
from steadesk.messages import SystemMessage, HumanMessage, AIMessage, ToolCallMessage, ToolResultMessage
from steadesk.telemetry.views import AgentTelemetryEvent
from steadesk.telemetry.tracker import ProductTelemetry
from steadesk.orchestrator.views import AgentResult, AgentStep
from steadesk.orchestrator.registry.core import Registry
from steadesk.platform import get_desktop
from steadesk.orchestrator.prompts.generator import Prompt
from steadesk.orchestrator.context import ContextManager
from steadesk.logs.logger import SessionLogger
from steadesk.llms.base import BaseChatLLM
from steadesk.safety import gui, policy
from steadesk.safety.control import TaskControl
from steadesk.settings import load_settings
from steadesk.safety.approvals import ApprovalGate, terminal_approver
from steadesk.orchestrator.usage import UsageTracker, BudgetExceeded
from steadesk.orchestrator.frames import FrameRecorder
from contextlib import nullcontext
from rich.markdown import Markdown
from rich.console import Console
import asyncio

logger = logging.getLogger(__name__)

PLAN_REQUEST = (
    "Before you do anything, write the plan for this task as a short numbered list: at most 8 steps, one line each, in plain "
    "words the user can check. Name the files, apps and sites you will use, and say which steps change, send or delete "
    "something. Only the list, no introduction. Don't use any tools yet."
)

# Further than this between two actions means the user moved the mouse
MOUSE_MOVED_PX = 12


class Agent:
    def __init__(self, instructions: list[str] | None = None, llm: BaseChatLLM=None, max_consecutive_failures: int=3, auto_minimize: bool=False, enable_telemetry: bool=False, enable_watchdog: bool=False, mcp_manager=None, approval_gate: ApprovalGate | None = None, max_steps: int | None = None):
        self.registry = Registry([
            desktop,
            app,
            files,
            shell,
            browser,
            web_search,
            web_fetch,
            excel,
            memory,
            done,
        ])
        self.browser_controller = BrowserController(BrowserConfig())
        self.instructions = list(instructions or [])
        self.agent_step = AgentStep()
        self.max_consecutive_failures = max_consecutive_failures
        self.max_steps = max_steps  # None = no limit (the evals set one)
        self.usage: UsageTracker | None = None
        self.auto_minimize = auto_minimize
        self.enable_watchdog = enable_watchdog
        self.llm = llm
        self.mcp_manager = mcp_manager
        # Decides which actions run, which ask the user, and which never run.
        self.approval_gate = approval_gate or ApprovalGate()
        self.telemetry = ProductTelemetry() if enable_telemetry else None
        if enable_watchdog:
            # Windows-only UIA event thread; imported lazily (it creates COM objects on import).
            from steadesk.orchestrator.watchdog.observer import WatchDog
            self.watchdog = WatchDog()
        else:
            self.watchdog = None
        self.desktop = get_desktop()
        self.console = Console()

    async def invoke(self, query: str, start_time=None, step_callback=None, stop_event=None, delta_callback=None, history: list[tuple[str, str]] | None = None,
                     budget_usd: float | None = None, usage_callback=None,
                     frame_recorder: FrameRecorder | None = None, control: TaskControl | None = None,
                     plan_first: bool = False, attachments: list[str] | None = None) -> AgentResult:
        """Invoke the agent with a query.

        ``history`` holds earlier (user query, final answer) pairs from the same chat
        session; they are pinned into context so follow-up questions have memory.
        ``budget_usd`` stops the task once its spend reaches it; ``usage_callback``
        gets the running totals after every model call; ``frame_recorder`` saves
        the screen of each step for replay. ``control`` lets the caller pause and
        resume and send messages; with it, moving the mouse yourself pauses the task.
        ``plan_first`` has the model write a plan that the user edits or turns down first.
        """
        if query.strip() == '':
            return AgentResult(is_done=False, error="Query is empty. Please provide a valid query.")
        # Token / dollar accounting for this task; budget_usd stops the task once reached.
        usage = UsageTracker(model=self.llm.model_name if self.llm else None, budget_usd=budget_usd)
        self.usage = usage
        steps_taken = 0
        session_log = SessionLogger(
            query=query,
            model_name=self.llm.model_name if self.llm else "unknown",
            start_time=start_time,
        )
        watched = control is not None  # someone is there to resume
        control = control or TaskControl(stop_event)
        stop_event = control.stop_event
        self.settings = self.desktop.settings = load_settings()
        self._screen_stale = False
        self._cursor = None
        self._tier = None
        answer = None
        error = None
        try:
            with (self.desktop.auto_minimize() if self.auto_minimize else nullcontext()):
                if self.watchdog:
                    self.watchdog.set_focus_callback(self.desktop.tree._on_focus_change)
                    self.watchdog.set_property_callback(self.desktop.tree._on_property_change)
                with self.watchdog if self.watchdog else nullcontext():
                    language = self.desktop.get_default_language()
                    tools_schema = self.registry.get_tools_schema()
                    # Merge tools from connected MCP servers
                    if self.mcp_manager:
                        tools_schema.extend(self.mcp_manager.get_all_tools())
                    system_prompt = Prompt.system_prompt(
                        desktop=self.desktop,
                        language=language, instructions=self.instructions
                    )
                    context = ContextManager()
                    context.pin(SystemMessage(content=system_prompt))
                    for past_query, past_answer in history or []:
                        context.pin(HumanMessage(content=past_query))
                        context.pin(AIMessage(content=past_answer or "(no answer)"))
                    attached, pictures = describe(attachments or [])
                    context.pin(HumanMessage(content=query + attached))
                    for picture in pictures:
                        context.pin(picture)
                    session_log.mark_ready()

                    if plan_first:
                        plan = await self._agree_on_plan(context, usage, usage_callback, stop_event)
                        if plan is None:
                            return AgentResult(is_done=True, content="You turned down the plan, so I haven't done anything.",
                                               steps=0, usage=usage.to_dict())
                        context.pin(AIMessage(content=plan))
                        context.pin(HumanMessage(content="I approve this plan. Carry it out, and tell me if something forces you to leave it."))

                    while True:
                        await control.wait_if_paused()
                        if stop_event.is_set():
                            raise RuntimeError("stopped")
                        for text in control.take_messages():
                            context.append(HumanMessage(content=f"(I wrote this while you were working.) {text}"))
                        self.agent_step.step_increment()
                        steps_taken = self.agent_step.steps
                        if self.max_steps and self.agent_step.steps > self.max_steps:
                            raise RuntimeError(f"Stopped: reached the limit of {self.max_steps} steps")
                        logger.debug(f"=== Step {self.agent_step.steps} ===")

                        # Retry logic for LLM failures
                        llm_response = None
                        for consecutive_failures in range(1, self.max_consecutive_failures + 1):
                            try:
                                logger.debug(f"Calling LLM (attempt {consecutive_failures})...")
                                if delta_callback and hasattr(self.llm, 'invoke_stream'):
                                    call = asyncio.to_thread(
                                        self.llm.invoke_stream, context.messages,
                                        tools=tools_schema, on_delta=delta_callback
                                    )
                                else:
                                    call = asyncio.to_thread(
                                        self.llm.invoke, context.messages, tools=tools_schema
                                    )
                                llm_response = await self._unless_stopped(call, stop_event)
                                logger.debug(f"LLM returned. tool_calls={len(llm_response.tool_calls) if llm_response.tool_calls else 0}, content_len={len(llm_response.content) if llm_response.content else 0}")
                                break
                            except Exception as e:
                                if stop_event.is_set():
                                    raise
                                logger.warning(f"LLM attempt {consecutive_failures} failed: {e}")
                                if consecutive_failures == self.max_consecutive_failures:
                                    if self.telemetry:
                                        self.telemetry.capture(AgentTelemetryEvent(
                                            query=query, error=str(e),
                                            steps=self.agent_step.steps,
                                            model=self.llm.model_name,
                                            provider=self.llm.provider,
                                            is_success=False
                                        ))
                                    error = str(e)
                                    raise  # Let finally handle cleanup

                        usage.add(llm_response.usage if llm_response else None)
                        if usage_callback:
                            usage_callback(usage.to_dict())
                        if usage.over_budget and llm_response and llm_response.tool_calls:
                            raise BudgetExceeded(
                                f"Stopped: this task reached its ${usage.budget_usd:.2f} budget "
                                f"(spent ${usage.cost_usd:.2f})."
                            )

                        if not llm_response or not llm_response.tool_calls:
                            answer = llm_response.content if llm_response else ""
                            logger.debug(f"Loop EXIT: no tool_calls. answer='{answer[:200] if answer else ''}'")
                            session_log.log_response(
                                step=self.agent_step.steps,
                                content=answer,
                                thinking=llm_response.thinking if llm_response else None,
                                tool_calls=None,
                                usage=llm_response.usage if llm_response else None
                            )
                            if not control.close():
                                context.append(AIMessage(content=answer or "(done)"))
                                context.end_turn()
                                continue
                            break

                        # Log LLM response in parallel (non-blocking)
                        session_log.log_response(
                            step=self.agent_step.steps,
                            content=llm_response.content,
                            thinking=llm_response.thinking,
                            tool_calls=llm_response.tool_calls,
                            usage=llm_response.usage
                        )

                        is_done = False
                        # Drop screenshot from batches that include a shell call
                        tool_calls = llm_response.tool_calls
                        has_shell = any(tc.name == 'shell' for tc in tool_calls)
                        if has_shell:
                            tool_calls = [tc for tc in tool_calls if tc.name != 'desktop' or tc.arguments.get('action') != 'screenshot']
                        for i, tool_call in enumerate(tool_calls):
                            tool_name = tool_call.name
                            tool_args = tool_call.arguments
                            tool_call_id = tool_call.id

                            context.append(ToolCallMessage(
                                content=(llm_response.content or "") if i == 0 else "",
                                tool_call_id=tool_call_id,
                                tool_item_id=tool_call.item_id,
                                tool_name=tool_name,
                                tool_input=tool_args,
                                provider_content=llm_response.provider_content if i == 0 else None,
                            ))

                            logger.debug(f"Tool call: {tool_name}({tool_args})")
                            if tool_name == 'done':
                                action_response = await self.registry.execute(tool_name=tool_name, desktop=None, browser=None, **tool_args)
                                answer = action_response.content
                                logger.debug(f"Loop EXIT: done tool called. answer='{answer[:200] if answer else ''}'  is_success={action_response.is_success}")
                                context.append(ToolResultMessage(
                                    content=answer or "",
                                    tool_call_id=tool_call_id,
                                    tool_name=tool_name
                                ))
                                session_log.log_tool_result(self.agent_step.steps, tool_name, answer or "")
                                is_done = True
                                break
                            else:
                                allowed, refusal = await self._clear_to_run(tool_name, tool_args, control, watched)
                                if stop_event.is_set():
                                    raise RuntimeError("stopped")
                                if not allowed:
                                    action_response = ToolResult(is_success=False, error=refusal)
                                # Route MCP-prefixed tools to the MCP manager
                                elif '__' in tool_name and self.mcp_manager:
                                    connector_id, original_name = tool_name.split('__', 1)
                                    try:
                                        result_text = await self.mcp_manager.call_tool(
                                            connector_id, original_name, tool_args
                                        )
                                        action_response = ToolResult(is_success=True, content=result_text)
                                    except Exception as mcp_err:
                                        action_response = ToolResult(is_success=False, error=str(mcp_err))
                                else:
                                    action_response = await self.registry.execute(
                                        tool_name=tool_name, desktop=self.desktop,
                                        browser=self.browser_controller, **tool_args
                                    )
                                    if watched and tool_name == 'desktop':
                                        self._cursor = self.desktop.cursor()
                                result_text = action_response.content if action_response.is_success else action_response.error
                                logger.debug(f"Tool result: is_success={action_response.is_success}, text='{(result_text or '')[:150]}'")
                                if not action_response.is_success:
                                    logger.info(f"Tool {tool_name} failed: {action_response.error}")

                                context.append(ToolResultMessage(
                                    content=result_text or "",
                                    tool_call_id=tool_call_id,
                                    tool_name=tool_name,
                                    image=action_response.image
                                ))

                                # Log tool result in parallel (non-blocking)
                                session_log.log_tool_result(self.agent_step.steps, tool_name, result_text or "")

                                frame = None
                                if frame_recorder:
                                    frame = await asyncio.to_thread(
                                        frame_recorder.record, self.agent_step.steps, tool_name, action_response.image
                                    )
                                # Stream step to API clients
                                if stop_event and stop_event.is_set():
                                    raise RuntimeError("stopped")
                                if step_callback:
                                    step_callback({
                                        "stepNumber": self.agent_step.steps,
                                        "thought": (llm_response.content or None) if i == 0 else None,
                                        "action": {"name": tool_name, "params": tool_args},
                                        "observation": result_text or "",
                                        "isError": not action_response.is_success,
                                        "tier": self._tier,
                                        "frame": frame,
                                    })

                        context.end_turn()
                        if is_done and control.close():  # else answer what was written at the last moment
                            logger.debug("Loop EXIT: is_done=True after done tool")
                            break
                        logger.debug(f"End of step {self.agent_step.steps}, looping...")

                if self.telemetry:
                    self.telemetry.capture(AgentTelemetryEvent(
                        query=query,
                        steps=self.agent_step.steps,
                        answer=answer,
                        model=self.llm.model_name,
                        provider=self.llm.provider,
                        is_success=True
                    ))
            return AgentResult(is_done=True, content=answer, steps=steps_taken, usage=usage.to_dict())
        except KeyboardInterrupt:
            logger.info("Interrupted by user (Ctrl+C).")
            error = "Interrupted by user"
            return AgentResult(is_done=False, error=error, steps=steps_taken, usage=usage.to_dict())
        except BudgetExceeded as e:
            error = str(e)
            logger.info(error)
            return AgentResult(is_done=False, error=error, steps=steps_taken, usage=usage.to_dict())
        except Exception as e:
            error = str(e)
            logger.exception("Agent task failed: %s", error)
            return AgentResult(is_done=False, error=error, steps=steps_taken, usage=usage.to_dict())
        finally:
            logger.debug(f"=== FINALLY cleanup === error={error}")
            control.closed = True
            self.agent_step.reset()
            if self.browser_controller._is_running and self.browser_controller._is_relay_mode:
                await self.browser_controller.stop()
            logger.debug("Finalizing session log...")
            session_log.finalize(self.llm.model_name)
            logger.debug("Session log finalized.")
            if self.telemetry and error:
                self.telemetry.flush()

    async def _agree_on_plan(self, context, usage, usage_callback, stop_event) -> str | None:
        """Ask the model for a plan and the user to approve it. None if turned down."""
        request = HumanMessage(content=PLAN_REQUEST)
        reply = await self._unless_stopped(asyncio.to_thread(self.llm.invoke, [*context.messages, request], tools=None), stop_event)
        usage.add(reply.usage)
        if usage_callback:
            usage_callback(usage.to_dict())
        plan = (reply.content or "").strip()
        if not plan or self.approval_gate.approver is None:
            return plan or "Work through the task step by step."
        question = ApprovalRequest(tool="plan", args={}, verdict=policy.Verdict("write", summary=plan))
        decision = await self.approval_gate.approver(question)
        if stop_event.is_set():
            raise RuntimeError("stopped")
        return (question.text or plan) if decision in ("approve", "always") else None

    @staticmethod
    async def _unless_stopped(call, stop_event):
        """Await a model call, but stop waiting as soon as the user presses Stop."""
        job = asyncio.ensure_future(call)
        while not job.done():
            if stop_event.is_set():
                # The thread can't be interrupted; its answer is dropped.
                job.add_done_callback(lambda j: j.cancelled() or j.exception())
                raise RuntimeError("stopped")
            await asyncio.wait({job}, timeout=0.1)
        return job.result()

    async def _judge(self, tool: str, args: dict) -> policy.Verdict:
        """Risk of a tool call, looking at the screen or page where that decides it."""
        if verdict := gui.off_limits(tool, args, self.settings):
            return verdict
        if tool == 'desktop':
            return await asyncio.to_thread(gui.classify_desktop, args, self.desktop, self.settings)
        if tool == 'browser':
            return await gui.classify_browser(args, self.browser_controller, self.settings)
        return policy.classify(tool, args)

    async def _clear_to_run(self, tool: str, args: dict, control: TaskControl, watched: bool) -> tuple[bool, str]:
        """Pause, takeover, risk and approval checks. Returns (allowed, message for the model)."""
        self._tier = None
        hands = tool == 'desktop' and args.get('action') not in ('screenshot', 'wait')
        if hands and watched and self.settings.pause_on_mouse and self._cursor:
            (x, y), (px, py) = self.desktop.cursor(), self._cursor
            if abs(x - px) + abs(y - py) > MOUSE_MOVED_PX:
                control.pause("You moved the mouse")
        if await control.wait_if_paused():
            self._screen_stale, self._cursor = True, None
        if control.stop_event.is_set():
            return False, "stopped"

        if tool == 'desktop' and args.get('action') == 'screenshot':
            self._screen_stale, self._cursor = False, None
        elif hands and self._screen_stale:
            # Later clicks and keys in the same batch relied on what didn't happen
            return False, "[SKIPPED] The screen may have changed since you last looked. Take a screenshot before using the mouse or keyboard again."

        verdict = await self._judge(tool, args)
        self._tier = verdict.tier
        front = await asyncio.to_thread(self.desktop.focused_target) if verdict.tier == 'write' else None
        allowed, refusal = await self.approval_gate.check(tool, args, verdict)
        if self.approval_gate.asked:
            self._cursor = None  # answering moves the mouse
            if await control.wait_if_paused():
                self._screen_stale = True
            # Answering brought Steadesk to the front: go back to the app being worked in.
            if front and front.pid and front.pid != gui.own_pid():
                await asyncio.to_thread(self.desktop.activate_pid, front.pid)
            if allowed and hands:
                again = await self._judge(tool, args)
                if self._screen_stale or (again.tier, again.summary) != (verdict.tier, verdict.summary):
                    allowed, refusal = False, "[SKIPPED] The screen changed while waiting for approval. Take a screenshot and try again."
        if hands and not allowed:
            self._screen_stale = True
        return allowed, refusal

    def print_response(self, query: str, start_time=None):
        """Print the response from the agent (terminal use: risky actions are confirmed on stdin)."""
        if self.approval_gate.approver is None:
            self.approval_gate.approver = terminal_approver
        response = asyncio.run(self.invoke(query, start_time=start_time))
        self.console.print(Markdown(response.content or response.error))
        if response.usage:
            u = response.usage
            cost = f"${u['cost_usd']:.4f}" if u.get("cost_usd") is not None else "cost n/a"
            cached = f", {u['cache_hit_rate']:.0%} cached" if u.get("cache_hit_rate") else ""
            self.console.print(f"[dim]{response.steps} steps · {u['total_tokens']:,} tokens{cached} · {cost}[/dim]")
