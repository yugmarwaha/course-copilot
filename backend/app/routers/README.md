# HTTP API

The API mounts all routes under `/api`. Requests select a course with
`X-Course-Id`. Omission selects course 1 for compatibility. Unknown courses
and lookups for objects owned by a different course return 404. Course
selection is a single-user organizational feature. It provides no user
authentication. The course list and GitLab credential are shared.

See [OpenAPI](http://localhost:8000/docs) for the running schema. Agent
and ingestion requests enqueue RQ jobs. Chat verifies its response during
the HTTP request. The Canvas token is only used for a read-only import.

## Routes

| Router | Method | Path | What it does |
|---|---|---|---|
| `courses.py` | GET, POST | `/api/courses` | List courses or create a named, color-coded course. |
| `courses.py` | PUT | `/api/courses/{id}` | Update a course name and color. |
| `study.py` | GET | `/api/study` | Tasks, quiz topic counts, deadlines, resource count and cards. |
| `study.py` | POST | `/api/tasks`, `/api/plan` | Add a task or generate up to seven study sessions. |
| `study.py` | PATCH, DELETE | `/api/tasks/{id}` | Complete, reopen or remove a task. |
| `study.py` | POST | `/api/cards`, `/api/cards/{id}/review` | Create a card or grade recall using the local date. |
| `study.py` | DELETE | `/api/cards/{id}` | Remove one card. |
| `study.py` | GET, POST, DELETE | `/api/chat` | Read the latest 50 turns, ask a question or clear the conversation. |
| `integrations.py` | POST | `/api/canvas/import` | Upsert assignments by Canvas host, course and assignment ID. |
| `integrations.py` | GET | `/api/calendar.ics` | Download an iCalendar snapshot for this course. |
| `health.py` | GET | `/api/health` | Returns `{"status": "ok"}`. |
| `resources.py` | GET | `/api/tags` | Returns `TAG_VOCABULARY` from `app/config.py`. |
| `resources.py` | GET | `/api/resources` | Lists every resource with its items as `ResourceOut`. |
| `resources.py` | POST | `/api/resources` | Creates a `file`, `url`, or `repo` resource and enqueues ingestion. Returns 201. Returns 422 if the URL carries a login, such as a pasted token. |
| `resources.py` | POST | `/api/resources/upload` | Saves picked files under `upload_dir`, creates one `file` resource, and enqueues ingestion. Returns 201. |
| `resources.py` | PATCH | `/api/resources/{resource_id}` | Changes `title` or `locator`. A new `locator` resets the status to `pending` and enqueues ingestion. A `locator` that carries a login returns 422. |
| `resources.py` | POST | `/api/resources/{resource_id}/reingest` | Resets the status to `pending` and enqueues ingestion. |
| `resources.py` | DELETE | `/api/resources/{resource_id}` | Deletes the resource and fires `resource_change_event` for its tags. Returns 204. |
| `resources.py` | PUT | `/api/resources/{resource_id}/bulk-tags` | Replaces the tags on every item at or under `path_prefix`. |
| `resources.py` | PUT | `/api/resource-items/{item_id}/tags` | Replaces the tags on one item and, when `meta` is present, its metadata. |
| `resources.py` | GET | `/api/resource-items/{item_id}` | Returns the full item content, which the UI uses to show a citation's source. |
| `agents.py` | GET | `/api/agents` | Lists each registered agent with its manifest, latest run, and `stale` flag. |
| `agents.py` | POST | `/api/agents/{agent_id}/runs` | Requests an on-demand run through `request_run`. Returns 202. |
| `agents.py` | GET | `/api/agents/{agent_id}/output` | Returns the latest succeeded run and its verified items. |
| `agents.py` | GET | `/api/runs/{run_id}` | Returns one run as `AgentRunOut`. |
| `agents.py` | GET | `/api/runs/{run_id}/tool-calls` | Returns the run's `ToolCall` rows, ordered by `step` and `id`. |
| `dashboard.py` | GET | `/api/dashboard` | Returns one `DashboardCard` for each agent with `dashboard_widget=True`. |
| `costs.py` | GET | `/api/costs/summary` | Returns `CostSummary` with LLM cost totals and cache-hit counts. |
| `credentials.py` | GET | `/api/credentials/{credential_ref}` | Returns `CredentialStatus` with `saved` set to whether a token is saved. Never returns the token. |
| `credentials.py` | PUT | `/api/credentials/{credential_ref}` | Encrypts the `CredentialSave` token through `SecretStore.save` and replaces any earlier one. Returns 204. |
| `quiz.py` | POST | `/api/quiz/attempts` | Starts an attempt from a succeeded `quiz_agent` run. Copies the run's verified questions into `quiz_attempt_questions` and returns `QuizAttemptOut`, which has no answers. Returns 201. |
| `quiz.py` | GET | `/api/quiz/attempts` | Lists attempts, newest first, as `QuizAttemptSummary`. |
| `quiz.py` | GET | `/api/quiz/attempts/{attempt_id}` | Returns the questions as `QuizAttemptOut`. It never returns answers or sources, even after submit. |
| `quiz.py` | POST | `/api/quiz/attempts/{attempt_id}/submit` | Scores the `QuizSubmit` answers on the server, stores each answer and `is_correct`, and returns `QuizReviewOut`. |
| `quiz.py` | GET | `/api/quiz/attempts/{attempt_id}/review` | Returns `QuizReviewOut`, with `correct_index` and each question's sources. |

## Know these before you call the API

- Ingestion runs on the RQ queue. The resource endpoints commit the row with `ingest_status="pending"`, call `enqueue("ingestion", worker.ingest_resource_job, resource.id)`, and return at once. A client polls `GET /api/resources` to see the status change.
- `POST /api/agents/{agent_id}/runs` always returns 202. On a cache hit, `request_run` creates a `from_cache=True` run with status `succeeded` before the response returns. Otherwise the run has status `queued`, and the request puts it on the `agents` queue. Set `force: true` in `RunRequest` to skip the cache.
- A tag edit or a delete calls `resource_change_event` during the request. That event calls `request_run` for each `on_resource_change` agent that reads a changed tag, so one tag edit can enqueue agent runs.
- `GET /api/agents/{agent_id}/output` and `GET /api/dashboard` resolve a cache-hit run to its `reused_run_id` run. They return only items with `verification_status == "verified"`.
- Error codes:
  - 404 means that an agent, run, resource, or item does not exist, that no item matches a bulk-tags `path_prefix`, or that a `credential_ref` is not `gitlab-pat`.
  - 422 means a bad `kind`, a tag outside `TAG_VOCABULARY`, a `relative_paths` value that is not a JSON array or does not align with `files`, an unsafe upload path, or an empty token. FastAPI also returns 422 when a body fails schema validation.
  - 500 from `PUT /api/credentials/{credential_ref}` means that the key file is not a valid key. The detail is the `SecretStoreError` message, which says how to fix the problem.
- `credential_ref` on `POST /api/resources` is stored only for a `repo` resource. A repo without one clones anonymously.
- `GET /api/runs/{run_id}/tool-calls` is the trace endpoint for the T5 Assignment Tracker page. It lists refused calls too. `run_tool_loop` in `app/core/tool_loop.py` writes those rows.
- `credentials.py` accepts only the `credential_ref` `gitlab-pat`, because one account-scoped GitLab PAT covers every repo. The token travels only in the PUT body, never in a URL, and no endpoint returns it. The router has no DELETE endpoint. `docs/decisions/ADR-0003-secret-store-fernet-key-file.md` explains why.
- A quiz starts with `POST /api/agents/quiz_agent/runs` and a body of `{"payload": {"text": "..."}}`. The page polls `GET /api/runs/{run_id}` until the status is `succeeded` or `failed`, then calls `POST /api/quiz/attempts` with that run id. A cache-hit run works too, because the router reads the questions from the reused run.
- `POST /api/quiz/attempts` returns 404 for an unknown run, 422 for a run of another agent, and 409 when the run is not `succeeded` (the detail holds the run's error, for example "No course material matched 'unit 7'") or when no question passed verification.
- `correct_index` and `source_refs` appear in the quiz attempt endpoints only in `QuizReviewOut`, which exists only after a submit. `GET /api/quiz/attempts/{attempt_id}/review` returns 409 before that. An attempt can be submitted once, and a second submit returns 409. A retake is a new `POST /api/quiz/attempts` with the same run id.
- A submit with a question id outside the attempt, a repeated id, or an `answer_index` outside the choices returns 422 and saves nothing. A question left out, or sent with a null index, counts as wrong.
- `shortfall` is `requested_count - verified_count`. The quiz is not padded, so the page must show it, along with `dropped_notes`.

## Follow these conventions when you add an endpoint

- Create the router with `APIRouter(prefix="/api", tags=[...])`. Import the module in `app/main.py` and add an `app.include_router(...)` line.
- Get a session with `db: Session = Depends(get_db)` from `app/database.py`. No LLM dependency exists. LLM work belongs in an agent or a worker job.
- Put request and response models in `app/schemas/api.py`. Two endpoints return plain dicts instead: `GET /api/agents/{agent_id}/output` and `GET /api/resource-items/{item_id}`.
- Import `worker` and `enqueue` inside the function, as the resource endpoints do. Because the import runs at call time, the `enqueued` fixture in `tests/conftest.py` can patch `app.core.queue.enqueue`.
- Start agent runs with `request_run`, not with `enqueue`. `request_run` applies the cache check and creates the `AgentRun` row.
- Check tags against `TAG_VOCABULARY` before you write `ResourceItemTag` rows, and call `resource_change_event` with the changed tags after you commit.

## Code that uses this folder

- `app/main.py` mounts all routers.
- `frontend/src/lib/api.ts` calls the tags, resources, upload, delete, reingest, bulk-tags, item-tags, item, dashboard, runs, cost, and both credentials endpoints. `frontend/vite.config.ts` proxies `/api` to the backend. The client does not call `/api/health`, `GET /api/agents`, the output endpoint, either `/api/runs/{run_id}` endpoint, or `PATCH /api/resources/{resource_id}`.
- `tests/integration/test_api.py` overrides `get_db` and tests tags, resource creation, upload, bulk tags, item tags, the agents list, the dashboard, run requests, and the cost summary. `tests/unit/test_tools.py` tests the trace endpoint. `tests/integration/test_credentials_api.py` tests both credentials endpoints.
- No test calls health, PATCH, reingest, DELETE, the output endpoint, `GET /api/runs/{run_id}`, or `GET /api/resource-items/{item_id}`.
