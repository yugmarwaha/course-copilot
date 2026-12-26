# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**Course Copilot** is a self-hosted, single-user, multi-course study
assistant: a harness of AI agents turns course resources (notes, the public
schedule/syllabus pages, GitLab repos) into grounded, always-current views.
Agents register through a declarative manifest. Prefer extending the
agent registry over adding agent-specific logic to the orchestrator.
Read `docs/harness.md` before touching agents or the orchestrator.

Preserve compatibility when changing these contracts:
- The fixed 11-tag resource vocabulary in `backend/app/config.py`.
- The `AgentManifest` contract shape and `agents/` directory discovery.
- The five built-in output archetypes' rendering/verification behavior.
- Every output item carries at least one `source_ref`; nothing unverified
  reaches the UI.

## Development Commands

### Docker Environment
```bash
docker compose up --build      # backend :8000, worker, frontend :5173, mysql, redis
docker compose logs -f [service_name]
docker compose exec backend [command]
```

### Backend (FastAPI / Python, sync SQLAlchemy)
```bash
# host tooling runs in a venv (python3 -m venv .venv && source .venv/bin/activate,
# then pip install -r backend/requirements.txt); venv activation does NOT load
# .env — compose and pydantic-settings do that, and tests need no .env at all
pytest tests/ -q               # SQLite + FakeLlm — no services or Google sign-in needed
ruff check backend/ tests/ mock_llm/
ruff format backend/ tests/ mock_llm/
alembic upgrade head           # run inside backend/ (auto-runs on startup)
```

### Frontend (React + TS + Vite + Tailwind)
```bash
cd frontend
npm run dev                    # BACKEND_ORIGIN=http://localhost:8000 outside compose
npx tsc --noEmit
```

## Architecture Notes

- Resolve the course from the URL and `X-Course-Id`. Keep each SQLAlchemy
  session bound to one course. Jobs recover the owner from the persisted row.
  Study records use `CourseScoped`. See ADR-0010.
- Course chat, planner, cards and integrations live in the study and
  integrations routers. Read `frontend/src/pages/README.md` for navigation.

- Route classification, generation and verification through `app/core/llm.py`.
  It logs usage and cost for OpenAI (default) and Gemini on Vertex AI.
  `LLM_PROVIDER` selects the provider. `LLM_BASE_URL` takes precedence for
  the Vertex-compatible mock and never receives the OpenAI key.
- Redis/RQ is the **agent job queue** ("agents" + "ingestion" queues, jobs
  in `app/worker.py`) — not a cache or session store.
- Caching = fingerprint of resolved input state on `AgentRun`; cache hits
  are `from_cache` runs pointing at the reused run. This is the main
  cost optimization.
- The verifier's failure policy (retry judgment once, then drop-and-
  disclose) is a documented, replaceable default.
- `quiz_attempts` / `quiz_attempt_questions` store quiz history; `credentials`
  holds the encrypted GitLab token.
- Tests fake the LLM by schema name (`tests/conftest.py::FakeLlm`) and
  record queue enqueues instead of running Redis.

## Documentation We Maintain

- Docs follow the `technical-writing` skill and must stay current
  (see `.claude/rules/keep-readmes-current.md`): folder `README.md` files,
  `docs/decisions/`, and `docs/cheat-sheet.md`.
- Read a folder's `README.md` before opening its code. It summarizes the folder,
  so you only open the files the task needs.

### Where to look

| Task | Read first |
|---|---|
| Any task | `docs/README.md` |
| Agents or `backend/app/core/` | `docs/harness.md` and `docs/decisions/` |
| Code in a folder | That folder's `README.md`. Its `CLAUDE.md` loads when you work there and says to read it. |
| A design choice | Add a record to `docs/decisions/` (see its `README.md`) |
