# backend/app/schemas/

This folder holds the Pydantic models that define the HTTP API's request bodies and
response shapes. Shared schemas live in `api.py`. Course, study and Canvas inputs live with their handlers in `routers/courses.py`, `routers/study.py` and `routers/integrations.py`. In `backend/`,
only the routers in `app/routers/` import these models. The schemas do not touch the
database or the LLM. They describe the JSON that crosses the wire.

## Twenty-nine schemas cover resources, agents, the dashboard, costs, credentials, and quizzes

| Schema | Where the routers use it | What it carries |
|---|---|---|
| `ResourceCreate` | It is the request body of `POST /api/resources`. | `kind`, `locator`, `title`, and an optional `credential_ref`. `title` defaults to `""`. |
| `ResourceUpdate` | It is the request body of `PATCH /api/resources/{resource_id}`. | An optional `title` and an optional `locator`. |
| `ItemTagsUpdate` | It is the request body of `PUT /api/resource-items/{item_id}/tags`. | The new `tags` list and an optional `meta` dict. |
| `BulkTagsUpdate` | It is the request body of `PUT /api/resources/{resource_id}/bulk-tags`. | `path_prefix` and the new `tags` list. `path_prefix` defaults to `""`. |
| `ResourceItemOut` | It is nested in `ResourceOut`. `PUT /api/resource-items/{item_id}/tags` also returns it. | `id`, `path`, `title`, `tags`, `meta`, and `content_preview`. |
| `ResourceOut` | `GET /api/resources`, `POST /api/resources`, `POST /api/resources/upload`, `PATCH /api/resources/{resource_id}`, `POST /api/resources/{resource_id}/reingest`, and `PUT /api/resources/{resource_id}/bulk-tags` return it. | `id`, `kind`, `locator`, `title`, `discovered_from_id`, `credential_ref`, `ingest_status`, `ingest_error`, `created_at`, and `items`. |
| `RunRequest` | It is the request body of `POST /api/agents/{agent_id}/runs`. | An optional `payload` dict and `force`. `force` defaults to `False`. |
| `OutputItemOut` | It is nested in `DashboardCard`. `GET /api/agents/{agent_id}/output` dumps it into a plain dict. | `id`, `archetype`, `position`, `payload`, `verification_status`, and `verifier_note`. |
| `AgentRunOut` | `POST /api/agents/{agent_id}/runs` and `GET /api/runs/{run_id}` return it. It is nested in `AgentOut` and `DashboardCard`. `GET /api/agents/{agent_id}/output` dumps it into a plain dict. | `id`, `agent_id`, `status`, `trigger`, `from_cache`, `reused_run_id`, `verification_summary`, `error`, `created_at`, and `finished_at`. |
| `ManifestOut` | It is nested in `AgentOut` and `DashboardCard`. | The ten `AgentManifest` fields. |
| `ToolCallOut` | `GET /api/runs/{run_id}/tool-calls` returns a list of it. | `id`, `step`, `name`, `args`, `status`, `result_preview`, and `created_at`. |
| `AgentOut` | `GET /api/agents` returns a list of it. | `manifest`, `latest_run`, and the `stale` flag. |
| `DashboardCard` | `GET /api/dashboard` returns a list of it. | `manifest`, `run`, the verified `items`, and the `stale` flag. |
| `SourceRefResolved` | No code uses it. | `resource_item_id`, `resource_id`, `title`, and `locator`. |
| `CostByAgent` | It is nested in `CostSummary`. | `agent_id`, `calls`, `input_tokens`, `output_tokens`, and `cost_usd`. |
| `CostSummary` | `GET /api/costs/summary` returns it. | `total_cost_usd`, `total_calls`, `by_purpose`, `by_agent`, `runs_requested`, and `runs_from_cache`. |
| `CredentialSave` | It is the request body of `PUT /api/credentials/{credential_ref}`. | `token`, typed `SecretStr`. |
| `CredentialStatus` | `GET /api/credentials/{credential_ref}` returns it. | `credential_ref` and `saved`. It never carries the token. |
| `QuizAttemptCreate` | It is the request body of `POST /api/quiz/attempts`. | `run_id` of a `quiz_agent` run. |
| `QuizQuestionOut` | It is nested in `QuizAttemptOut`, and `QuizReviewQuestionOut` extends it. | `id`, `position`, `question`, `choices`, and `topic`. No answer and no source. |
| `QuizAttemptBase` | `QuizAttemptOut` and `QuizReviewOut` extend it. | `id`, `raw_request`, `scope`, `requested_count`, `verified_count`, `shortfall`, `dropped_notes`, `count_note`, `completed`, `score`, `total`, `created_at`, and `completed_at`. |
| `QuizAttemptOut` | `POST /api/quiz/attempts` and `GET /api/quiz/attempts/{attempt_id}` return it. | The base fields and the `QuizQuestionOut` list. |
| `QuizAttemptSummary` | `GET /api/quiz/attempts` returns a list of it. | `id`, `raw_request`, `scope`, `score`, `total`, `created_at`, and `completed_at`. |
| `QuizAnswerIn` | It is nested in `QuizSubmit`. | `question_id` and `answer_index`. `answer_index` defaults to `None`, which leaves the question unanswered. |
| `QuizSubmit` | It is the request body of `POST /api/quiz/attempts/{attempt_id}/submit`. | The `answers` list. |
| `QuizSourceOut` | It is nested in `QuizReviewQuestionOut`. | `resource_item_id`, `excerpt`, and the item's `title`, which is `None` if the item was deleted. |
| `QuizReviewQuestionOut` | It is nested in `QuizReviewOut`. | The `QuizQuestionOut` fields plus `correct_index`, `student_answer_index`, `is_correct`, and `source_refs`. |
| `QuizReviewOut` | `POST /api/quiz/attempts/{attempt_id}/submit` and `GET /api/quiz/attempts/{attempt_id}/review` return it. | The base fields and the `QuizReviewQuestionOut` list. |

`SourceRefResolved` appears only in its class definition in `api.py`. No file in
`backend/`, `tests/`, or `frontend/src/` references it.

## Several fields hold more than their type shows

- The schemas check types only. No schema has a validator. `ResourceCreate.kind` is a plain `str`, and `create_resource` in `resources.py` rejects a value other than `file`, `url`, or `repo` with 422. The two tag endpoints in `resources.py` check `tags` against `TAG_VOCABULARY` and also reject a bad tag with 422.
- `bulk_update_tags` strips slashes from both ends of `BulkTagsUpdate.path_prefix`. An empty result selects every item of the resource. Any other value selects the items at or under that sub-path.
- `RunRequest.force=True` skips the cache check, so the orchestrator regenerates even when the inputs have not changed.
- `ResourceItemOut.content_preview` is not a model column. The routers fill it with the first 300 characters of `ResourceItem.content_text`.
- `ResourceOut.items` defaults to `[]`. The `_resource_out` helper in `resources.py` calls `ResourceOut.model_validate` and then replaces `items` with `ResourceItemOut` objects that it builds by hand. The hand-built objects set `content_preview` and set `meta` to `item.meta or {}`.
- `ManifestOut.trigger` is a plain `str`, while `AgentManifest.trigger` is a `Literal`. The routers build `ManifestOut` with `ManifestOut(**manifest.model_dump())`.
- `OutputItemOut.payload` is a plain `dict`. It does not check the payload against the archetype again.
- `CostSummary.runs_requested` counts every `AgentRun` row, and that count includes cache hits. `runs_from_cache` counts the rows with `from_cache=True`.
- `CredentialSave.token` is a `SecretStr`, so its repr and logs show `**********` instead of the token. `save_credential` in `credentials.py` calls `get_secret_value()` to read it.

## The schemas sit between the ORM models and the archetypes

- `ResourceItemOut`, `ResourceOut`, `OutputItemOut`, `AgentRunOut`, and `ToolCallOut` set `ConfigDict(from_attributes=True)`. The routers call `model_validate` on ORM rows from `app/models/` for the last four. The routers build `ResourceItemOut` by keyword instead.
- Each of these schemas exposes a subset of the columns. For example, `OutputItemOut` omits `agent_run_id` and `verification_attempts`, and `ResourceOut` omits `updated_at`.
- `app/core/archetypes.py` defines `SourceRef`, the five archetype item classes, and `validate_payload`. The orchestrator calls `validate_payload` on each payload before it writes an `OutputItem`. `OutputItemOut.payload` carries the stored result as a plain dict.
- `ManifestOut` has the same ten fields as `AgentManifest` in `app/core/manifest.py`. It has none of the `AgentManifest` validators and does not set `frozen` or `extra="forbid"`.

## The current schemas follow a few conventions

- Every class is in `api.py` and subclasses `BaseModel`.
- Request bodies end in `Create`, `Update`, `Request`, or `Save`. Response schemas end in `Out`, except `DashboardCard`, `CostByAgent`, `CostSummary`, `CredentialStatus`, and `SourceRefResolved`.
- A schema sets `model_config = ConfigDict(from_attributes=True)` when it maps to an ORM model.
- In the current routers, every endpoint that returns a schema names that schema, or a list of it, as the return annotation. FastAPI takes that annotation as the response model.
- `agent_output` in `agents.py` does not follow that pattern. Its return annotation is `dict`. It builds `AgentRunOut` and `OutputItemOut` objects, converts them with `model_dump()`, and returns them inside a plain dict with the keys `run` and `items`. The response model for `GET /api/agents/{agent_id}/output` is therefore `dict`, not a schema from this folder.
- `get_resource_item` in `resources.py` also returns a plain dict and uses no schema from this folder.
- `frontend/src/lib/api.ts` holds the matching TypeScript types. Its first line says that it mirrors `api.py`.

## Code that uses this folder

- `app/routers/resources.py` imports `ResourceCreate`, `ResourceUpdate`, `ItemTagsUpdate`, `BulkTagsUpdate`, `ResourceItemOut`, and `ResourceOut`.
- `app/routers/agents.py` imports `AgentOut`, `AgentRunOut`, `ManifestOut`, `OutputItemOut`, `RunRequest`, and `ToolCallOut`.
- `app/routers/dashboard.py` imports `AgentRunOut`, `DashboardCard`, `ManifestOut`, and `OutputItemOut`.
- `app/routers/costs.py` imports `CostByAgent` and `CostSummary`.
- `app/routers/credentials.py` imports `CredentialSave` and `CredentialStatus`.
- `frontend/src/lib/api.ts` mirrors most of these shapes by hand. It has no type for `AgentOut`, `ToolCallOut`, or `SourceRefResolved`. It writes the `CostByAgent` shape inline inside `CostSummary`.
- No test imports `app.schemas`. `tests/integration/test_api.py` reads a few fields from the JSON responses, such as `ingest_status`, `credential_ref`, `items`, `manifest`, `stale`, `status`, and `total_cost_usd`. It does not call `GET /api/agents/{agent_id}/output`, `GET /api/runs/{run_id}`, or `GET /api/runs/{run_id}/tool-calls`. `tests/integration/test_credentials_api.py` reads `saved` from `GET /api/credentials/gitlab-pat`.
