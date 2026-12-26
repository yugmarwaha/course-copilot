# backend/app/

This folder is the Course Copilot backend. It is a FastAPI app plus an RQ worker that share one codebase and one image. Both use sync SQLAlchemy. The database is MySQL in `docker-compose.yml` and in-memory SQLite in `tests/`. Read [`docs/harness.md`](../../docs/harness.md) before you change agents or the orchestrator.

## Each subfolder has its own README

| Folder | What lives there | README link |
|---|---|---|
| `agents/` | One module per agent, each with a `MANIFEST` and a `run` function. | [agents README](agents/README.md) |
| `core/` | The harness: registry, orchestrator, archetypes, verifier, LLM client, queue, and agent tools. | [core README](core/README.md) |
| `core/ingestion/` | The code that turns a `Resource` into tagged `ResourceItem` rows. | [ingestion README](core/ingestion/README.md) |
| `models/` | The SQLAlchemy ORM models. | [models README](models/README.md) |
| `routers/` | One FastAPI `APIRouter` per area of the HTTP API. | [routers README](routers/README.md) |
| `schemas/` | The Pydantic request and response models for the API. | [schemas README](schemas/README.md) |
| `migrations/` | The Alembic environment and migration versions. | [migrations README](migrations/README.md) |

## Top-level modules wire the app together

| Module | Responsibility |
|---|---|
| `config.py` | Defines `Settings`, which `get_settings` loads from the environment and `.env`. Holds `TAG_VOCABULARY`, `OUTPUT_ARCHETYPES`, and `MODEL_PRICES_PER_MTOK`. The fixed 11-tag `TAG_VOCABULARY` must not change, because agents depend on it. |
| `database.py` | Defines `Base`, `CourseScoped`, session filters and the `get_db` and `job_session` entry points. HTTP sessions use `X-Course-Id` (default 1). Workers resolve ownership by the persisted job target. |
| `main.py` | Builds `app`. Unless `app_env` is `"test"`, the `lifespan` hook runs `_migrate_with_retry`, which tries `alembic upgrade head` up to 30 times, 2 seconds apart. `tests/conftest.py` sets `APP_ENV=test` before it imports the app, so tests skip this step. The hook then calls `get_registry` so a broken `agents/` folder fails at startup. `main.py` adds CORS for the origins in `cors_origins` and includes the routers listed in the [API guide](routers/README.md). |
| `worker.py` | Holds the RQ job functions. `run_agent_job` calls `execute_run`, and `ingest_resource_job` calls `ingest_resource`. Each job opens its own session. |
| `mcp_server.py` | The MCP server for `MCP_COURSE_ID` (default 1) over stdio, started with `docker compose exec -T backend python -m app.mcp_server`. It registers four tools and one resource. `list_deadlines` returns upcoming deadlines from the Deadline agent with titled citations. `get_agent_output` and the resource `copilot://agents/{agent_id}/output` return an agent's latest verified items with the run id, `stale`, and the dropped count. `get_run` returns one run's status and error. `request_quiz` is the only write: it calls `request_run` for the Quiz agent, or returns a quiz run started in the last 30 minutes that has not finished. Every answer passes through `_scrub`, which removes URL logins and GitLab tokens. An unknown agent is a `ToolError` or `ResourceError` that lists the known agents. The design is in `docs/decisions/ADR-0006-mcp-server.md`. |
| `__init__.py` | Empty. |

## Study workflows

The course catalog and encrypted GitLab token are shared. Every other table
belongs to a course. Study requests call the API directly for tasks, card
reviews, progress and chat. Chat retrieves passages and verifies answers in
the request. Canvas imports use one request per page and store tasks locally.
See [ADR-0010](../../docs/decisions/ADR-0010-course-workspaces.md).

## Redis carries two job queues

Redis and RQ are the job queue, not a cache or a session store. `core/queue.py` defines `enqueue`, and the `worker` service runs `rq worker agents ingestion`.

- The `agents` queue runs `worker.run_agent_job`.
- The `ingestion` queue runs `worker.ingest_resource_job`.

## A request reaches the worker through the orchestrator

An agent run starts in `routers/agents.py`, which calls `request_run` in `core/orchestrator.py`. The MCP tool `request_quiz` in `mcp_server.py` calls `request_run` the same way. If the agent is `cacheable`, the request does not force a run, and the input fingerprint matches the last materialized run, `request_run` stores a `from_cache` run and makes no LLM call. Otherwise it stores a `queued` run and enqueues `run_agent_job`. The worker then calls `execute_run`, which calls the agent's `run`, validates and verifies each item, and stores the output. The [core README](core/README.md) lists every step.

A resource starts in `routers/resources.py`, which enqueues `ingest_resource_job`. The worker calls `ingest_resource`, which extracts and classifies items. If ingestion succeeds, `ingest_resource` calls `resource_change_event`. That event calls `request_run` for each `on_resource_change` agent that reads a changed tag. The [ingestion README](core/ingestion/README.md) lists every step.

## All LLM calls go through core/llm.py

Every LLM call goes through `LlmClient` in `core/llm.py`, which logs each call and its cost to `llm_calls`. `LLM_PROVIDER` selects OpenAI (default) or Gemini. An explicit `LLM_BASE_URL` overrides either provider with the Vertex-compatible mock. The backend and worker share the root `.env` through Compose.

## Run the checks from the repo root

These commands come from `CLAUDE.md`.

- `pytest tests/ -q` runs the tests on SQLite with `FakeLlm`. It needs no services and no `.env`.
- `ruff check backend/ tests/ mock_llm/` lints the Python code.
- `ruff format backend/ tests/ mock_llm/` formats the Python code.
- `alembic upgrade head` applies migrations. Run it inside `backend/`. The backend also runs it at startup.
