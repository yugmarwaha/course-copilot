# ADR-0004: Contain the tool loop and keep its trace safe to store and show

- **Date:** 2026-11-05
- **Status:** accepted
- **Code:** `backend/app/core/tool_loop.py`

## Problem

`run_tool_loop` lets an agent's model ask for tool calls. A file in the repo
can talk the model into asking for anything, so the loop must stay safe when
the model is hijacked. It must also record every requested call in the
`ToolCall` trace, which the UI shows and MySQL stores.

## Decision

- The loop declares and runs only tools in both `tools` and the manifest.
  Any other call gets a `not_allowed` row and never runs.
- Every requested call is one step, run or not. At `max_steps` the loop
  stops with no further model call. Calls past the budget get a `refused`
  row ("step limit reached") and never run.
- `ToolRefused` becomes `refused` with its message. Any other exception,
  `SystemExit` included, becomes `error` with only the exception type. The
  server log keeps the details.
- Each row is committed as soon as its call is decided, so the trace
  survives a failed run and the orchestrator's rollback.
- Before anything uses a call, the loop makes a safe copy of its name and
  args. Args that MySQL's JSON column can't store, or that would change if
  repaired, are refused. The handler gets its own copy, so it can't change
  what the trace records.
- The preview shows sizes and counts, never content. Unusual key names and
  numbers are hidden.
- Every tool reply is wrapped with `wrap_untrusted`. The loop adds
  `UNTRUSTED_NOTICE` to the prompt if it is missing.
- Model errors are not caught. The orchestrator marks the run `failed`.
- Fixed limits keep the trace and the model's input small: names 128
  characters (the column size), args 2,000 characters and 32 levels deep,
  previews 500 characters, and refusal text sent to the model 1,000
  characters. Args over a limit are refused, not cut, so a tool never runs
  on part of a request.
- Step numbers continue across loop calls in one run, so an agent that runs
  the loop twice gets one ordered trace. `max_steps` below 1 or a missing
  `ctx.llm` raises `ValueError`.

## Rejected

| Option | Why not |
|---|---|
| Count only calls that ran | A model that asks only for refused calls never stops, and each round is a paid model call. |
| Drop calls past the budget from the trace | The trace must show every requested call. |
| Send the exception message back | Library messages can hold server paths or file contents. |
| Preview the first 300 characters | Reading `.env` would put a token in the UI. |
| Hide secret-looking text in the preview | Pattern lists are never complete. |
| Each tool wraps its own output | Every future tool must remember to do it. |
| Catch model errors, return `stopped="error"` | Changes the contract, and a broken run could pass as normal. |
| Repair broken text in args | The tool would run on args the model never sent. |

## Consequences

- The trace can hold more rows than `max_steps`, because one model turn
  may ask for more calls than the budget has left.
- The trace doesn't show commit messages or file content. The agent's
  evidence is in its output's `source_refs`.
- Gemini 3 requires each function call's thought signature to come back
  unchanged on the next turn; the first live run failed with a 400 error
  without it. `FunctionCall` in `llm.py` now carries the signature both
  ways. A live check of a turn with two calls then failed with a 400
  error, because each reply went back as its own message.
  `_group_tool_replies` in `llm.py` now sends all replies to one turn in
  one message, and the same live check passes.
