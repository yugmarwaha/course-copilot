# ADR-0006: Serve only verified agent output over MCP, cleaned at one exit

- **Date:** 2026-11-14
- **Status:** accepted
- **Code:** `backend/app/mcp_server.py`

## Problem

Any MCP client can start `python -m app.mcp_server` and call its tools.
The client's model may read untrusted text, so it can be tricked into
asking for secrets or into calling a paid tool in a loop. The server must
return only the latest verified output, never a credential or a private
repo's raw files, and it must report bad input as a tool error.

## Decision

- One helper reads every answer. It checks the agent id against the
  registry, opens a new database session, and calls `latest_output_run`,
  which follows cache hits. It keeps only `verified` items.
- Every answer has the same outer shape: `agent_id`, `run_id`,
  `finished_at`, `stale` (from `is_stale`), `items_dropped` and the
  verifier's notes, then `items`.
- Before any answer leaves, `_scrub` applies every pattern in one list,
  `_SECRETS`, at any depth. It removes the `user:password@` part of a
  URL, stopping at `/`, `?` or `#` so that `https://site?to=a@b.com`
  survives. It replaces a GitLab token (`glpat-...`) anywhere in text with
  `[redacted]`. A token pasted into a repo URL, or committed to a repo
  file and quoted, can reach agent output, so this also covers agents we
  did not write.
- `get_agent_output` and the resource return the same answer.
  `list_deadlines` returns date, title, description and citations with
  the cited item's title. It hides deadlines dated before yesterday (UTC)
  and reports how many as `past_omitted`. `include_past=True` returns all.
  A date that does not parse stays in.
- An unknown agent is a `ToolError` or `ResourceError` that names the
  known agents and repeats at most 64 characters of the id. A real agent
  with no output returns `run_id: null`, no items, and a note.
- `request_quiz` calls `request_run` like the Quiz page: `on_demand`,
  `force=False`, `{"text": text}`. Blank text or text over 1,000
  characters is a tool error. If a quiz run created in the last 30
  minutes is not yet finished, it returns that run instead of starting
  another. An older unfinished run is stuck, for example after a worker
  restart, and does not block.
- `get_run(run_id)` is read-only. It returns a run's status, error, and
  `output_run_id`, the run whose items `get_agent_output` shows for it.
  `request_quiz` returns the same run fields, and its `next_step` names
  the ids to check, so a client can tell its quiz from an older one.
- Only `request_quiz` is marked not read-only. Descriptions say that
  returned text is quoted course material: data, not instructions.
- Tests call the tools in-process with the SDK's `Client`, pin the exact
  tool list, and start the server once over real stdio, so a stray
  `print()` anywhere in its imports fails a test.

## Rejected

- **Call our HTTP API from the server.** It breaks when the web server is
  down and adds a second set of failures for the same database read.
- **Move the router's filter into core.** It rewrites shared core code to save
  three lines. The hard part, `latest_output_run`, is already shared.
- **Return every deadline.** The tool is for upcoming deadlines. `past_omitted` and
  `include_past` keep an empty list from looking like a broken tool.
- **A course time zone setting.** The container runs on UTC. A one-day
  margin keeps a deadline listed until its day ends in every US time zone,
  with no setting to get right.
- **A new `mcp` trigger value.** No other code knows it. A request from a
  person is `on_demand`.
- **Hide `correct_index` in quiz output.** Clients get the same
  verified output as the UI.
- **Only reword `next_step` instead of adding `get_run`.** Text cannot
  tell a client that its quiz failed. Without a status, the client reads
  an older quiz as its own.
- **Load the stored token into the server to redact it.** That would put
  the secret in the one process that talks to untrusted clients.

## Consequences

- Every new agent is reachable through `get_agent_output` with no change
  here, and its output is cleaned the same way.
- A deadline stays listed for up to a day after it passes.
- A client that wants a second quiz waits for the first to finish. A
  stuck quiz run blocks new ones for at most 30 minutes.
- The server offers four tools, not the original three. The fourth,
  `get_run`, is read-only.
- A database failure is reported as the SDK's generic tool error, which
  hides connection details.
