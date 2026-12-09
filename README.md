# Course Copilot

A local, single-user study assistant for one course. You point it at the
course's resources (your notes, the public schedule and syllabus pages, and
GitLab lecture and project repos). A set of AI agents, coordinated by a
harness, turns them into views that stay current: what's due, which topics
were covered, quizzes on demand, an exam cheat sheet, and whether your
project repo is on track.

Everything runs on your machine. Nothing is deployed.

## Features

- **Agent harness** (`backend/app/core/`): agents plug in through a
  declarative manifest. The orchestrator resolves resource tags, runs
  upstream agents first in dependency order, rejects cycles, caches runs by
  an input fingerprint, and propagates staleness down the chain.
- **Grounded output**: every output item cites at least one source. A
  verifier checks each item against its source, and unverified items never
  reach the UI.
- **Agents** (`backend/app/agents/`):
  - Deadline agent: schedule and project specs to a timeline.
  - Concept Coverage tracker: syllabus topics marked covered or upcoming.
  - Quiz agent: turns a free-text request into verified questions; the
    server scores attempts and stores them.
  - Repo Progress agent: inspects a project repo with a sandboxed tool loop
    and reports status against upcoming deadlines.
  - Exam Cheat Sheet agent: builds candidate entries for an exam, which you
    pin into a one-page sheet.
- **Safety**: tool paths are confined to the repo, untrusted content is
  marked before it reaches the model, and GitLab tokens are encrypted at rest
  with Fernet.
- **MCP server** (`backend/app/mcp_server.py`): exposes deadlines, agent
  output and quiz requests to any MCP client.
- **Ingestion**: LLM classification onto a fixed 11-tag vocabulary, plus a
  crawler that registers each link found on the schedule and syllabus pages.
- **Cost accounting**: every LLM call is logged per run, and the Dashboard
  shows total spend and cache savings.
- **Frontend** (React, TypeScript, Vite, Tailwind): Dashboard, Resources,
  Quiz, Assignment Tracker and Cheat Sheet pages.

## Getting started

Requirements: Docker with Docker Compose, and a Google Cloud project with
Vertex AI enabled (or use the mock LLM below).

```bash
cp .env.template .env
# edit .env: set the MySQL passwords, GOOGLE_CLOUD_PROJECT and GCLOUD_CONFIG_DIR
docker compose up --build
```

- Frontend: http://localhost:5173
- API docs: http://localhost:8000/docs

The LLM is Google Cloud Vertex AI through the `google-genai` SDK. It signs in
with Application Default Credentials, so there is no API key:

```bash
gcloud auth application-default login
```

Docker Compose mounts your gcloud config folder read-only into the backend
and worker containers. Set the model in `LLM_MODEL`, and optionally override
it per purpose with the `LLM_MODEL_*` variables.

### Mock LLM (no Google sign-in)

```bash
# in .env: LLM_BASE_URL=http://mock-llm:9000
docker compose --profile mock up --build
```

The mock (`mock_llm/main.py`) speaks the Vertex `generateContent` shape and
returns minimal valid JSON for each call's schema. To script exact responses,
use its `/control` API:

```bash
curl -X POST http://localhost:9000/control/enqueue \
  -H 'Content-Type: application/json' \
  -d '{"match": "You classify one resource",
       "json": {"tags": ["personal-notes"], "lecture_number": 5,
                "date": null, "reasoning": "scripted"}}'
```

Each scripted response is used by one matching request.
`GET /control/requests` shows what the app sent.

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt

pytest tests/ -q                      # SQLite + fake LLM, no services needed
ruff check backend/ tests/ mock_llm/
ruff format --check backend/ tests/ mock_llm/

cd frontend && npm install && npx tsc --noEmit
```

The tests need no `.env`, MySQL, Redis or Google sign-in.

## Repository layout

```
backend/
  app/core/          harness: orchestrator, verifier, LLM layer, manifest
                     contract, registry, SecretStore, tool loop
  app/core/ingestion classifier, schedule/syllabus crawler, repo fetch
  app/agents/        agent plug-in directory (add a module to register it)
  app/routers/       HTTP API
  app/migrations/    Alembic schema
  app/mcp_server.py  MCP server over stdio
frontend/
  src/archetypes/    output renderer registry
  src/pages/         Dashboard, Resources, Quiz, Assignment Tracker, Cheat Sheet
mock_llm/            controllable Vertex stand-in (compose profile "mock")
tests/               unit and integration tests
sample_resources/    demo notes files
docs/                harness contract, design decisions, cheat-sheet design
```
