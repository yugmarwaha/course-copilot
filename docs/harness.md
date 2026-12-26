# The Harness: Contracts and Extension Points

All resource resolution, runs, dependency outputs, traces, costs and cache
lookups use the course bound to the SQLAlchemy session. The worker obtains
that scope from the persisted target. HTTP clients send `X-Course-Id`.
MCP selects `MCP_COURSE_ID`. See [ADR-0010](decisions/ADR-0010-course-workspaces.md).


This is the reference for how agents plug into Course Copilot's
orchestration engine, and where the harness can be extended. Read it before
writing an agent.

## 1. The agent manifest contract

An agent is one Python module in `backend/app/agents/` that defines two things:

```python
from app.core.manifest import AgentContext, AgentManifest

MANIFEST = AgentManifest(
    agent_id="syllabus_policy_qa",        # unique, stable
    display_name="Syllabus Policy Q&A",
    description="Answers policy questions from the syllabus, with citations.",
    required_resource_tags=["syllabus"],  # fixed vocabulary only (app/config.py)
    optional_upstream_agents=[],          # agent_ids whose output this agent consumes
    output_archetype="text_block",        # one of the registered archetypes
    trigger="on_demand",                  # or on_resource_change / on_upstream_update
    cacheable=True,
    dashboard_widget=False,
)

def run(ctx: AgentContext) -> list[dict]:
    ...
```

Adding a conforming module to `agents/` is the **only** registration step.
If a new agent needs an edit to `app/core/`, the design is wrong: any agent
must run with zero changes to core harness code.

`run(ctx)` returns a list of plain dicts. Each one conforms to the
manifest's `output_archetype` (see `app/core/archetypes.py`) and carries at
least one `source_ref` (`{resource_item_id, excerpt}`, or structured
`evidence` for claims about `project-code`). The harness validates,
verifies, and stores them; agents never touch the database or the UI.

What `ctx` provides:

- `ctx.resources`: `{tag: [ResourceItemView, …]}` for each required tag,
  resolved against the **current** tag state (user edits included).
  Missing tags resolve to `[]`; agents degrade gracefully and never crash.
- `ctx.upstream`: `{agent_id: [verified payload dicts]}` for available
  upstream agents.
- `ctx.request`: the on-demand request payload (for example, the quiz
  free text).
- `ctx.llm.generate(prompt, response_schema=…)`: the only LLM access an
  agent gets. Every call is token- and cost-logged against the run.
- `ctx.allowed_tools`: the manifest's optional `tools` list, the only tools
  the tool loop will run for this agent (§5).

## 2. Output archetypes

Five fixed shapes, rendered generically by the frontend and verified
generically by the grounding verifier:

| archetype | payload fields (plus `source_refs`) |
|---|---|
| `timeline_item` | `date`, `title`, `description` |
| `status_item` | `label`, `detail` (optional extra `state` badge) |
| `qa_item` | `question`, `choices[]`, `correct_index` |
| `card_item` | `front`, `back` |
| `text_block` | `heading`, `body` |

A new archetype can be added: register the schema with
`register_archetype()` in `backend/app/core/archetypes.py` and the renderer
with `registerArchetype()` in `frontend/src/archetypes/registry.tsx`. The
five built-in archetypes must keep rendering and verifying exactly as
before, because every agent depends on them.

## 3. The run lifecycle

`request_run → [cache check] → queue → execute_run → validate → verify → store`

- **Triggers.** `on_resource_change` fires from resource add, edit, and
  re-tag events through deterministic tag matching (no LLM, so it stays
  cheap). `on_demand` fires from the API (`POST /api/agents/{id}/runs`).
  `on_upstream_update` fires when an upstream agent produces new output.
- **Caching.** For a `cacheable` agent, `request_run` fingerprints the
  resolved inputs (item ids, content hashes, request payload, and upstream
  output). A match with the last verified run is recorded as a `from_cache`
  AgentRun and costs zero LLM calls. The Dashboard cost panel reports
  "N of M requested runs served from cache".
- **Verification.** Every output item passes the generic grounding check in
  `app/core/verifier.py`: an LLM judge decides whether the cited evidence
  supports the item. The default failure policy is to *retry the judgment
  once, then drop the item and disclose the drop* in `verification_summary`
  (shown in the UI). The policy is replaceable.

## 4. Harness features

1. **Upstream dependency resolution**:
   `orchestrator.resolve_upstream_outputs` runs upstreams in topological
   order, runs missing or stale upstreams first, rejects cycles, and returns
   upstream payloads and run ids for the fingerprint.
2. **Upstream update propagation**:
   `orchestrator.propagate_upstream_update` queues `on_upstream_update`
   agents.
3. **SecretStore** (`app/core/secret_store.py`): encrypted-at-rest storage
   for a GitLab PAT. Public repos clone anonymously and never touch it. The
   raw token never exists in plaintext in the database, config, or logs.
4. **Path confinement and untrusted content**: `tools.resolve_inside` and
   `untrusted.wrap_untrusted` (§5, §6).
5. **The tool loop**: `tool_loop.run_tool_loop` (§5).
6. **The MCP server**: `app/mcp_server.py` (§7).

These must stay stable: the 11-tag vocabulary, the manifest contract's
shape (including the `tools` field), the five built-in archetypes'
behavior, the plug-in discovery mechanism, the signatures of
`run_tool_loop`, `resolve_inside`, `repo_tools` and `wrap_untrusted`, the
`ToolCall` table and its endpoint, and the LLM environment contract
(`LLM_BASE_URL` and `LLM_MODEL` are honored by all LLM traffic, so the mock
service in `mock_llm/` can script responses).

## 5. Tools and the tool loop

Most agents are one structured `generate()` call inside a fixed graph: a
*workflow*. An agent that lists `tools` in its manifest gets a model-driven
loop instead: the model decides which tool to call next, and the harness
decides whether to run it.

```python
MANIFEST = AgentManifest(..., tools=["list_files", "read_file", "git_log"])

def run(ctx: AgentContext) -> list[dict]:
    root = repo_fetch.local_clone_path(item.locator)
    result = run_tool_loop(ctx, prompt, repo_tools(root), max_steps=6)
    ...
```

- `app/core/tools.py`: `ToolSpec` (what the model sees, plus a handler it
  never sees), the three read-only repo tools, and `resolve_inside`, which
  every path-taking tool calls.
- `app/core/llm.py`: `generate_with_tools(messages, tools)` makes one model
  turn and returns its `function_calls` (empty when the model answers). It
  is cost-logged like every other call. The message format is documented
  there; no SDK types reach harness code.
- `app/core/tool_loop.py`: `run_tool_loop`. Its docstring is the contract:
  an allowlist from `ctx.allowed_tools`, refusals and errors returned to the
  model, a step budget, and a `ToolCall` row per requested call.
- `GET /api/runs/{run_id}/tool-calls`: the trace, refused calls included.

Design for a compromised model. A crawled page or a repo file can talk the
model into asking for anything; the loop is safe only if the allowlist, the
argument checks and the budget hold no matter what it asks for. The tests
check exactly that with a scripted model.

## 6. Untrusted content

Resource text goes into a prompt only through
`wrap_untrusted(content, source)` (`app/core/untrusted.py`), with
`UNTRUSTED_NOTICE` in the prompt. The markers tell the model which text is
data. They lower the odds that an injection works; they don't replace §5's
containment.

## 7. The MCP server

`app/mcp_server.py` exposes Course Copilot over the Model Context Protocol,
stdio transport, from inside the backend container:

```bash
docker compose exec -T backend python -m app.mcp_server
```

Any MCP client can launch that command; the MCP server docstring shows how
to check it with the MCP Inspector. The server reads through the same
models and helpers as the API. It is read-only except `request_quiz`, and
never returns credentials. stdout belongs to the protocol: log to stderr.
