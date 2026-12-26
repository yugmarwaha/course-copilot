# backend/app/core/

This folder is the harness. It finds agents, runs them, validates and verifies their output, and stores the result. It also holds the only LLM client, the job queue, and the tools that agents may call. Agents in `app/agents/` plug in through the `AgentManifest` contract, and `docs/harness.md` states the rule for this folder: adding an agent must never need an edit here.

## Each module owns one part of the harness

| Module | Responsibility | Key functions or classes |
|---|---|---|
| `registry.py` | Scans `AGENTS_PACKAGE = "app.agents"` and registers every module that defines `MANIFEST` and `run`. It skips a module with no `MANIFEST` and logs a warning. It raises an error for a `MANIFEST` that is not an `AgentManifest`, a missing `run`, or a duplicate `agent_id`. | `AgentRegistry`, `RegisteredAgent`, `get_registry`, `reset_registry` |
| `manifest.py` | Defines the agent contract and the context an agent runs with. Validates tags, tools, and the archetype when a manifest is built. | `AgentManifest`, `AgentContext`, `ResourceItemView` |
| `orchestrator.py` | Resolves inputs and upstream agents, applies the cache, triggers runs, and executes them. | `request_run`, `execute_run`, `resource_change_event`, `resolve_resources`, `resolve_upstream_outputs`, `propagate_upstream_update`, `compute_fingerprint`, `is_stale`, `latest_output_run`, `DependencyCycleError` |
| `archetypes.py` | Holds the five output schemas and the citation schema. | `SourceRef`, `validate_payload`, `register_archetype`, `known_archetypes` |
| `verifier.py` | Asks an LLM judge whether each item's cited evidence supports it. | `verify_item`, `VerificationPolicy`, `DEFAULT_POLICY`, `ItemVerdict` |
| `retrieval.py` | Ranks 1,200-character passages with 200 characters of overlap. Combines keyword and OpenAI embedding ranks, checks exact excerpts and asks the verifier before saving an answer. | `search`, `ask` |
| `llm.py` | Wraps the OpenAI and Google Gen AI SDKs and writes one `LlmCall` row with cost for every call. | `LlmClient`, `BoundLlm`, `client_kwargs`, `compute_cost_usd`, `parse_json_lenient` |
| `queue.py` | Puts jobs on Redis through RQ. | `enqueue` |
| `tools.py` | Declares tools for the tool loop and ships three read-only repo tools. | `ToolSpec`, `ToolRefused`, `repo_tools`, `resolve_inside`, `KNOWN_TOOLS` |
| `tool_loop.py` | Runs a model-driven tool conversation for one agent. | `run_tool_loop`, `ToolLoopResult`, `ToolCallRecord` |
| `untrusted.py` | Marks resource text as data inside a prompt. | `wrap_untrusted`, `UNTRUSTED_NOTICE` |
| `secret_store.py` | Encrypts the GitLab personal access token with Fernet and stores only the ciphertext in `credentials`. Keeps the key in the file at `settings.secret_key_path`. | `SecretStore`, `SecretStoreError` |
| `__init__.py` | Empty. | None |

Session filters cover resource resolution, upstream lookups, cache hits, tool
traces and cost totals. See [ADR-0010](../../../docs/decisions/ADR-0010-course-workspaces.md).
Chat uses at most three previous turns as context and eight passages as
evidence. Embedding calls use `text-embedding-3-small` with 256 dimensions.
They have their own cost purpose. Retrieval falls back to keyword ranking
if the provider cannot embed. The answer model still needs to be available.

## A run moves through seven steps

1. A trigger calls `request_run(db, agent_id, trigger, request, force)`. `POST /api/agents/{agent_id}/runs` calls it with `trigger="on_demand"` for any registered agent. `resource_change_event` calls it for each `on_resource_change` agent whose `required_resource_tags` overlap the changed tags. That match uses no LLM.
2. If the manifest sets `cacheable=True`, `force` is false, and a materialized run exists, `request_run` checks the cache. A materialized run is the latest `succeeded` run that is not a cache hit. A cache hit needs two things: no agent upstream of this one is stale, and `compute_fingerprint` equals the stored one. The fingerprint hashes the agent id, each item's id, `content_hash` and `meta` (so editing a lecture number or date invalidates the cache), the run id behind each installed upstream's current output, and the request payload.
3. If the fingerprint equals the one on the materialized run, `request_run` stores a new `AgentRun` with `from_cache=True` and `reused_run_id` set, and returns it. That run makes no LLM call.
4. Otherwise `request_run` stores a `queued` run and calls `enqueue("agents", worker.run_agent_job, run.id)`. The worker calls `execute_run`.
5. `execute_run` sets the status to `running` and resolves resources. `resolve_upstream_outputs` then runs every stale or missing upstream, dependencies first, and returns their verified payloads and run ids. `execute_run` stores the fingerprint on the run, builds an `AgentContext` with a `BoundLlm`, and calls the agent's `run(ctx)`.
6. `execute_run` passes every draft through `validate_payload`, then sets the status to `verifying`. It calls `verify_item` on each payload and stores one `OutputItem` with the verdict.
7. `execute_run` writes `verification_summary` with `items_total`, `items_dropped`, and `notes`, sets the status to `succeeded`, and commits. Any exception up to this point rolls back and sets the status to `failed` with `error`. After the commit, `propagate_upstream_update` queues the `on_upstream_update` agents that depend on this one. An error there is logged and does not change the run's status.

## Security and dependency features

| File | Function | Behavior |
|---|---|---|
| `orchestrator.py` | `resolve_upstream_outputs` | Orders every installed ancestor, dependencies first, with a loop that has no recursion limit. Raises `DependencyCycleError` with the path for a cycle. Runs each ancestor whose inputs changed or that has no output, inside the same worker job. A missing upstream, or one whose run fails, resolves to no output. Tests: `tests/unit/test_upstream.py`. Design: `docs/decisions/ADR-0007-upstream-dependencies.md`. |
| `orchestrator.py` | `propagate_upstream_update` | Calls `request_run` with `trigger="upstream_update"` for each `on_upstream_update` agent that lists this agent, so the fingerprint still decides whether it runs. Skips agents in `exclude`. One failing dependent does not stop the others. |
| `secret_store.py` | `SecretStore.save`, `SecretStore.get` | `save` encrypts the token with Fernet and replaces any earlier one. `get` decrypts it, or raises `SecretStoreError` with a message that says how to fix the problem. `has` reports whether a token is saved. The first use creates the key file at `secret_key_path` with owner-only permissions. Tests: `tests/unit/test_secret_store_encryption.py` and `tests/integration/test_credentials_api.py`. `test_secret_store.py` also covers `test_secret_store_round_trips_an_encrypted_token` and `test_private_repo_ingestion_reports_missing_token_instead_of_crashing`. Design: `docs/decisions/ADR-0003-secret-store-fernet-key-file.md`. |
| `tools.py` | `resolve_inside` | Refuses absolute paths, escapes through `..` or symlinks, and anything inside `.git/`. Tests: `tests/unit/test_resolve_inside.py`. Design: `docs/decisions/ADR-0002-resolve-then-check-paths.md`. |
| `untrusted.py` | `wrap_untrusted` | Neutralizes marker-like text in the content and escapes `source`. Tests: `tests/unit/test_untrusted.py`. Design: `docs/decisions/ADR-0001-neutralize-fake-untrusted-markers.md`. |
| `tool_loop.py` | `run_tool_loop` | Declares and runs only tools in both `tools` and the manifest. Stops at `max_steps`, counting refused calls. Records every requested call as a `ToolCall` row, committed as it happens, with a preview of sizes and counts but never content. Wraps every tool reply with `wrap_untrusted`. Tests: `tests/unit/test_tool_loop.py`. Design: `docs/decisions/ADR-0004-tool-loop.md`. |


## Some code must not change

`docs/harness.md` lists these as fixed:

- The 11-tag vocabulary, `TAG_VOCABULARY` in `app/config.py`.
- The shape of `AgentManifest`, including the `tools` field.
- The plug-in discovery mechanism in `registry.py`.
- The behavior of the five shipped archetypes: `timeline_item`, `status_item`, `qa_item`, `card_item`, and `text_block`.
- The signatures `run_tool_loop(ctx, prompt, tools, max_steps=DEFAULT_MAX_STEPS)`, `resolve_inside(root, relative)`, `repo_tools(root)`, and `wrap_untrusted(content, source)`.
- The `ToolCall` table and `GET /api/runs/{run_id}/tool-calls`.
- The LLM environment contract. All LLM traffic honors `LLM_BASE_URL` and `LLM_MODEL`.

`Settings.model_for` checks the per-purpose override, then `LLM_MODEL`, then the provider default. `LLM_BASE_URL` selects the Vertex-compatible mock with placeholder credentials.

For a new output type, register the schema with `register_archetype` and a renderer with `registerArchetype()` in `frontend/src/archetypes/registry.tsx`.

## Know these before you change core

- Every LLM call goes through `LlmClient.generate` or `LlmClient.generate_with_tools`. Both reject a purpose outside `VALID_PURPOSES` (`classification`, `generation`, and `verification`) and call `_log_call`, which writes an `LlmCall` row with `cost_usd` from `MODEL_PRICES_PER_MTOK`. A model with no price entry logs a cost of 0 and a warning.
- `BoundLlm` always uses `purpose="generation"` and the run's `agent_run_id`. The verifier calls `LlmClient.generate` with `purpose="verification"`.
- `usage_tokens` counts `thoughts_token_count` as output tokens, because thinking models bill them at the output rate.
- `VerificationPolicy.max_attempts` is 2. The judge runs once, runs once more if it says unsupported, and then drops the item with its reason as `note`. A `source_ref` that cites a missing `ResourceItem` drops the item at once with `attempts=0` and no LLM call.
- The verifier does not drop an item whose excerpt is missing from the source. It tells the judge `excerpt verbatim-present in source: NO` and lets the judge decide.
- One draft that fails `validate_payload` fails the whole run, and the verifier sees none of the drafts.
- `request_run`, `is_stale`, and `execute_run` all take the upstream run ids from `_upstream_run_ids`, so their fingerprints agree. A cache hit for an upstream keeps the old run id, so its consumers stay cached.
- `is_stale` is true if the agent's own inputs changed or any agent upstream of it is stale. A cycle counts as stale. `request_run` and `is_stale` never raise `DependencyCycleError`. Only `resolve_upstream_outputs` raises it, so the run fails with the cycle path in `error`.
- A request for one agent can run several. The upstream runs have `trigger="upstream_update"` and call the model like any other run. Upstreams refreshed this way do not re-queue dependents in the same group, so nothing runs twice.
- `queue.py` uses two queues, `agents` for `worker.run_agent_job` and `ingestion` for `worker.ingest_resource_job`. Redis is the job broker only.
- `enqueue` gives every job `job_timeout=settings.job_timeout_seconds` (default 900, env `JOB_TIMEOUT_SECONDS`) unless the caller passes its own `job_timeout`. An agent run (the tool loop, a `git pull`, inline upstream runs, and verification) can take longer than RQ's default of 180 seconds. RQ would then stop the job and `execute_run` would mark the run `failed`. The 900-second default gives the run room. Tests: `tests/unit/test_queue_timeout.py`.
- `registry.py` skips modules whose names start with `_`, and `get_registry` caches the scan until `reset_registry` runs.
- `FakeLlm` lives in `tests/conftest.py` and overrides `_call_api` and `_call_api_tools`.

## The ingestion subfolder has its own README

`ingestion/` turns a `Resource` into tagged `ResourceItem` rows. See [ingestion/README.md](ingestion/README.md).

## Other code depends on this folder

- The agents in `app/agents/` import `AgentManifest` and `AgentContext`, and call the LLM through `ctx.llm`. See [the agents README](../agents/README.md).
- `app/worker.py` builds one `LlmClient` and calls `execute_run` from `run_agent_job`.
- `app/routers/agents.py` calls `request_run`, `is_stale`, and `latest_output_run`. `app/routers/dashboard.py` calls `is_stale` and `latest_output_run`. `app/routers/resources.py` calls `resource_change_event` and `enqueue`. `app/routers/credentials.py` calls `SecretStore.save` and `SecretStore.has`. See [the routers README](../routers/README.md).
- `app/main.py` loads the registry at startup.
- Tests: `tests/conftest.py`, the files in `tests/unit/` such as `test_orchestrator.py`, `test_upstream.py`, `test_verifier.py`, `test_tools.py`, `test_tool_loop.py`, `test_queue_timeout.py`, and `test_registry.py`, and `tests/integration/test_api.py`.
