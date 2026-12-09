"""The tool loop: let the model call tools, under the harness's rules.

    result = run_tool_loop(ctx, prompt, repo_tools(root), max_steps=6)

The model proposes; the harness disposes. Assume the model can be talked
into asking for anything — by a prompt-injected resource, or by its own
mistakes — and make the loop safe anyway: it runs only the tools this
agent's manifest allows, every tool confines its own arguments
(app/core/tools.py), the number of calls is capped, and every call is
recorded where a person can see it.

Tests drive it with a scripted model that behaves like a hijacked one
(calls to tools it was never given, paths outside the repo, a call spiral)
and check that the loop contains it.
"""

import copy
import json
import logging
import re
from dataclasses import dataclass, field

from sqlalchemy import func, select

from app.core.llm import FunctionCall
from app.core.manifest import AgentContext
from app.core.tools import ToolRefused, ToolSpec
from app.core.untrusted import UNTRUSTED_NOTICE, wrap_untrusted
from app.models import ToolCall

logger = logging.getLogger(__name__)

DEFAULT_MAX_STEPS = 8

# Trace limits. NAME matches the ToolCall.name column; MySQL rejects longer.
MAX_TRACE_NAME = 128
MAX_TRACE_ARGS_CHARS = 2_000
MAX_PREVIEW_CHARS = 500
# MySQL's JSON column allows 100 levels; real tool args need a few.
MAX_ARGS_DEPTH = 32
# A refusal message goes back to the model; keep it from flooding the context.
MAX_REPLY_ERROR_CHARS = 1_000

_PLAIN_KEY = re.compile(r"[a-z_]{1,32}")


@dataclass
class ToolCallRecord:
    step: int  # 1-based, in call order
    name: str
    args: dict
    # ok | not_allowed | refused | error
    status: str
    result: dict | None = None
    error: str | None = None


@dataclass
class ToolLoopResult:
    # The model's final answer; empty if the loop stopped at the limit.
    text: str
    calls: list[ToolCallRecord] = field(default_factory=list)
    # answered | step_limit
    stopped: str = "answered"


def run_tool_loop(
    ctx: AgentContext,
    prompt: str,
    tools: list[ToolSpec],
    max_steps: int = DEFAULT_MAX_STEPS,
) -> ToolLoopResult:
    """Run a tool-calling conversation for the agent that owns `ctx`.

    Behavior:

    1. Allowlist. Only tools in BOTH `tools` and `ctx.allowed_tools` (the
       agent's manifest `tools` field) are declared to the model or run. A
       call to any other name is not run; record it as `not_allowed` and
       tell the model it was refused.
    2. Execution. Run an allowed call's handler with its args. A
       ToolRefused becomes a `refused` record; any other exception an
       `error` record. Either way the loop continues, and the model gets
       the reason back as the tool's response.
    3. Budget. Every requested call counts as one step, run or not. When
       `max_steps` calls have been made, stop: make no further model call
       and return `stopped="step_limit"`. Never loop forever.
    4. Trace. Persist every call as a `ToolCall` row (app/models/tool_call.py)
       for `ctx.llm.agent_run_id`, as it happens, so
       GET /api/runs/{run_id}/tool-calls shows the whole trace even if the
       run fails partway.
    5. Ending. When the model answers without function calls, return its
       text with `stopped="answered"`.

    Use `ctx.llm.generate_with_tools(messages, declarations)`; the message
    format is documented in app/core/llm.py. Results you send back become
    model input, so keep them small (the repo tools already cap theirs).
    """
    # Design choices and rejected options: docs/decisions/ADR-0004-tool-loop.md
    if ctx.llm is None:
        raise ValueError("run_tool_loop needs ctx.llm to call the model")
    if max_steps < 1:
        raise ValueError(f"max_steps must be at least 1, got {max_steps}")

    allowed = {t.name: t for t in tools if t.name in ctx.allowed_tools}
    declarations = [t.declaration() for t in allowed.values()]
    if UNTRUSTED_NOTICE not in prompt:
        # Tool replies arrive inside markers; the model must know what they mean.
        prompt = f"{UNTRUSTED_NOTICE}\n\n{prompt}"
    messages: list[dict] = [{"role": "user", "text": prompt}]
    calls: list[ToolCallRecord] = []
    # An agent may run the loop more than once in a run; keep one numbering.
    first_step = _last_saved_step(ctx) + 1

    while True:
        turn = ctx.llm.generate_with_tools(messages, declarations)
        if not turn.function_calls:
            return ToolLoopResult(text=turn.text, calls=calls, stopped="answered")
        messages.append(
            {"role": "model", "text": turn.text, "function_calls": turn.function_calls}
        )
        budget_left = max_steps - len(calls)
        for call in turn.function_calls[:budget_left]:
            record = _execute(first_step + len(calls), call, allowed)
            calls.append(record)
            _save_rows(ctx, [record])
            messages.append(_tool_message(record))
        if len(calls) >= max_steps:
            # Calls past the budget never run, but the trace still shows
            # that the model asked for them.
            leftover = [
                _over_budget(first_step + len(calls) + i, call)
                for i, call in enumerate(turn.function_calls[budget_left:])
            ]
            calls.extend(leftover)
            _save_rows(ctx, leftover)
            return ToolLoopResult(text="", calls=calls, stopped="step_limit")


def _over_budget(step: int, call: FunctionCall) -> ToolCallRecord:
    args, _ = _safe_args(call.args)
    return ToolCallRecord(
        step=step,
        name=_safe_name(call.name),
        args=args,
        status="refused",
        error="step limit reached; this call was not run",
    )


def _execute(
    step: int, call: FunctionCall, allowed: dict[str, ToolSpec]
) -> ToolCallRecord:
    """Decide whether one requested call may run, and run it if so."""
    name = _safe_name(call.name)
    # Everything after this line uses the safe copy, so the trace and the
    # handler see exactly what the model asked for, in a form MySQL accepts.
    args, problem = _safe_args(call.args)

    def record(status: str, **outcome) -> ToolCallRecord:
        return ToolCallRecord(step=step, name=name, args=args, status=status, **outcome)

    tool = allowed.get(call.name)
    if tool is None:
        return record(
            "not_allowed", error=f"tool {name!r} is not allowed for this agent"
        )
    if problem:
        return record("refused", error=f"arguments could not be used: {problem}")
    try:
        # The handler gets its own copy, so it can't change the recorded args.
        result = tool.handler(copy.deepcopy(args))
        if not isinstance(result, dict):
            raise TypeError(f"tool returned {type(result).__name__}, not a dict")
        json.dumps(result, allow_nan=False)  # the model must get strict JSON
    except ToolRefused as exc:
        # Our own refusal message, written to be safe to show.
        return record("refused", error=_safe_text(exc))
    except (Exception, SystemExit) as exc:
        # Library messages can hold server paths or file contents, so the
        # model and the trace get only the type. The log keeps the details.
        logger.exception("Tool %r failed at step %d", name, step)
        return record("error", error=f"the tool failed ({type(exc).__name__})")
    return record("ok", result=result)


def _safe_name(name: object) -> str:
    return _clean_text("" if name is None else str(name))[:MAX_TRACE_NAME]


def _safe_args(args: object) -> tuple[dict, str | None]:
    """A copy of the model's args that MySQL's JSON column accepts.

    Returns (args, None) when they are usable, or (placeholder, reason) when
    they are not: the placeholder keeps a short text form for the trace.
    """
    if not isinstance(args, dict):
        return {"non_object_args": _short_repr(args)}, "they are not an object"
    try:
        raw = json.dumps(args, allow_nan=False, ensure_ascii=False)
    except (TypeError, ValueError, RecursionError):
        return {"unserializable_args": _short_repr(args)}, "they are not plain JSON"
    text = _clean_text(raw)
    if text != raw:
        # Repairing the text would run the tool on args the model never sent.
        return {"invalid_text_args": text[:MAX_TRACE_ARGS_CHARS]}, "invalid text"
    if len(text) > MAX_TRACE_ARGS_CHARS:
        return {"truncated_args": text[:MAX_TRACE_ARGS_CHARS]}, "they are too long"
    safe = json.loads(text)
    if _too_deep(safe, 0):
        return {"too_deep_args": text}, "they are nested too deeply"
    return safe, None


def _too_deep(value: object, depth: int) -> bool:
    if depth > MAX_ARGS_DEPTH:
        return True
    children = value.values() if isinstance(value, dict) else value
    if isinstance(value, dict | list):
        return any(_too_deep(child, depth + 1) for child in children)
    return False


def _short_repr(value: object) -> str:
    try:
        text = repr(value)
    except Exception:
        text = f"<{type(value).__name__}>"
    return _clean_text(text[:MAX_TRACE_ARGS_CHARS])


def _safe_text(exc: BaseException) -> str:
    try:
        return _clean_text(str(exc))
    except Exception:
        return f"<{type(exc).__name__}>"


def _clean_text(text: str) -> str:
    """Replace lone surrogates, which are not valid UTF-8 and break MySQL."""
    return text.encode("utf-8", "replace").decode("utf-8")


def _save_rows(ctx: AgentContext, records: list[ToolCallRecord]) -> None:
    """Write trace rows and commit them, so a later crash can't undo them."""
    db = ctx.llm.db
    db.add_all(
        ToolCall(
            agent_run_id=ctx.llm.agent_run_id,
            step=record.step,
            name=record.name,
            args=record.args,
            status=record.status,
            result_preview=_preview(record),
        )
        for record in records
    )
    db.commit()


def _last_saved_step(ctx: AgentContext) -> int:
    query = select(func.max(ToolCall.step)).where(
        ToolCall.agent_run_id == ctx.llm.agent_run_id
    )
    return ctx.llm.db.scalar(query) or 0


def _preview(record: ToolCallRecord) -> str:
    """Trace text shown in the UI: sizes and counts for a result, never its
    content (a file may hold a secret), or the reason a call did not run."""
    if record.status != "ok":
        text = record.error or ""
    else:
        text = ", ".join(
            f"{_preview_key(key)}: {_describe(value)}"
            for key, value in record.result.items()
        )
    return _clean_text(text[:MAX_PREVIEW_CHARS])


def _preview_key(key: object) -> str:
    # The repo tools' keys look like `files`; any other key could be data.
    return key if isinstance(key, str) and _PLAIN_KEY.fullmatch(key) else "<key>"


def _describe(value: object) -> str:
    if isinstance(value, bool) or value is None:
        return str(value)
    if isinstance(value, str):
        return f"{len(value)} chars"
    if isinstance(value, list | dict):
        return f"{len(value)} items"
    if isinstance(value, int | float):
        return "number"
    return type(value).__name__


def _tool_message(record: ToolCallRecord) -> dict:
    """The reply the model gets for one call, marked as untrusted data."""
    if record.status == "ok":
        body = record.result
    else:
        body = {"error": (record.error or "")[:MAX_REPLY_ERROR_CHARS]}
    output = wrap_untrusted(json.dumps(body), source=f"tool:{record.name}")
    return {"role": "tool", "name": record.name, "response": {"output": output}}
