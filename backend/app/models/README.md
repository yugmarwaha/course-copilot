# backend/app/models/

Each module in this folder defines SQLAlchemy ORM models for one area of the app.
Every model subclasses `Base`, a plain `DeclarativeBase` from `app/database.py`, and
uses typed `Mapped[...]` columns. The models do not create tables. The Alembic
migrations in `app/migrations/versions/` create them, and `app/main.py` runs
`alembic upgrade head` at startup unless `app_env` is `test`.

## Data ownership

`Course` and `Credential` are global. The remaining models inherit
`CourseScoped` and carry a non-null, indexed `course_id`. A session has
one owner throughout its lifetime. The API checks the course exists before
a handler runs. Jobs and MCP set the owner independently.

## Model directory

| Model | Table | What one row is | Key relationships |
|---|---|---|---|
| `Course` | `courses` | Course name and color | Shared switcher catalog |
| `StudyTask` | `study_tasks` | Manual task, study session or imported assignment | Unique external ID per course |
| `Flashcard` | `flashcards` | Front, back, next review day, interval and count | One course |
| `ChatTurn` | `chat_turns` | Question, answer and cited excerpts | One course |
| `PassageVector` | `passage_vectors` | Cached embedding keyed by item and text digest | Removed with the resource item |
| `Resource` | `resources` | A file, URL, or repo that the user added, or one that the app found by crawling | `items` (`ResourceItem`). `discovered_from_id` points at another `Resource`. |
| `ResourceItem` | `resource_items` | One unit of content that agents read and cite. A `file` or `url` resource has one item. A `repo` resource has one item per file or subfolder. | `resource_id` points at `Resource`. `tag_rows` (`ResourceItemTag`). |
| `ResourceItemTag` | `resource_item_tags` | One tag on one item | `resource_item_id` points at `ResourceItem`. The pair (`resource_item_id`, `tag`) is unique. |
| `AgentRun` | `agent_runs` | One run of an agent, or one request that the cache served | `items` (`OutputItem`, ordered by `position`). `reused_run_id` points at another `AgentRun`. |
| `OutputItem` | `output_items` | One output item in an archetype shape | `agent_run_id` points at `AgentRun`. |
| `LlmCall` | `llm_calls` | One LLM API call with its token counts and cost | `agent_run_id` points at `AgentRun`, and `resource_id` points at `Resource`. Both are nullable. |
| `ToolCall` | `tool_calls` | One tool call that a model asked for, whether it ran or not | `agent_run_id` points at `AgentRun`. |
| `Credential` | `credentials` | One stored secret for `SecretStore` | None |
| `QuizAttempt` | `quiz_attempts` | One quiz request and its score | `questions` (`QuizAttemptQuestion`). `agent_run_id` points at `AgentRun`. |
| `QuizAttemptQuestion` | `quiz_attempt_questions` | One question in an attempt and the student's answer | `quiz_attempt_id` points at `QuizAttempt`. |

Migration `001` creates every table except `tool_calls`. Migration `002` adds `tool_calls`.

## Several columns hold more than their type shows

- Status columns are plain strings, not database enums. Each model lists the allowed values in a comment:
  - `Resource.ingest_status` is `pending`, `ingesting`, `ready`, or `error`.
  - `AgentRun.status` is `queued`, `running`, `verifying`, `succeeded`, or `failed`.
  - `OutputItem.verification_status` is `verified` or `dropped`.
  - `ToolCall.status` is `ok`, `not_allowed`, `refused`, or `error`.
- `AgentRun.trigger` records the cause of the run: `resource_change`, `on_demand`, `upstream_update`, or `manual`.
- `AgentRun.input_fingerprint` is a hash of the resolved inputs: the resource item ids, their content hashes, and the upstream run ids. Two runs with the same fingerprint saw the same inputs. A run that the cache served has `from_cache=True` and `reused_run_id` set, and it has no `OutputItem` rows of its own. The API reads its output from the reused run.
- `AgentRun.verification_summary` is a JSON object that the verifier fills: `{"items_total": N, "items_dropped": M, "notes": [...]}`. `request_payload` holds the on-demand request, or `None`.
- `OutputItem.payload` holds the archetype fields from `app/core/archetypes.py`, including `source_refs`. Dropped items stay in the table for the disclosure report, and the UI does not show them.
- `ResourceItem.content_hash` is a string of up to 64 characters. The fingerprint uses it. `content_text` is empty for `project-code` items, which keep git evidence in `meta`. On MySQL, `content_text` uses `Text(2**24)`.
- `ResourceItem.meta` is a JSON object of metadata that the classifier extracts and the user can edit, such as a lecture number or a date. Its default is `{}`.
- `ResourceItemTag` does not record whether the classifier or the user added a tag. `ResourceItem.tags` returns the sorted tag strings.
- `LlmCall` has one row per LLM call, with `purpose` (`classification`, `generation`, `verification` or `embedding`), `model`, `input_tokens`, `output_tokens`, and `cost_usd`. Calls inside a run set `agent_run_id`. Calls during ingestion set `resource_id`.
- `ToolCall` has one row per requested call, with `step`, `name`, `args` (JSON), `status`, and `result_preview`. A refused call also gets a row. The UI shows `result_preview`, so the row must not hold a secret.

## Credential and quiz tables

- `credentials` (`Credential`) is written by `SecretStore` in `app/core/secret_store.py`. The columns are `id`, `credential_ref` (unique), `encrypted_value` (`LargeBinary`, nullable), `created_at`, and `updated_at`. `SecretStore.save` stores the Fernet ciphertext in `encrypted_value` and adds no columns. Fernet keeps its own nonce inside the ciphertext, and the key lives in a file outside the database. The table must hold ciphertext only.
- `quiz_attempts` (`QuizAttempt`) stores quiz attempts from the Quiz page. The columns are `id`, `course_id`, `raw_request`, `resolved_scope` (JSON), `agent_run_id`, `score`, `created_at`, and `completed_at`.
- `quiz_attempt_questions` (`QuizAttemptQuestion`) stores each question in an attempt. The columns are `id`, `course_id`, `quiz_attempt_id`, `question_payload` (the `qa_item` payload as the app presented it), `topic`, `student_answer_index`, and `is_correct`. The `topic` column feeds the study planner and quiz accuracy breakdown.

`app/routers/quiz.py` and `tests/integration/test_quiz_api.py` import `QuizAttempt` and `QuizAttemptQuestion`. The router fills `resolved_scope` with the quiz agent's `quiz_scope` plus `dropped_notes`, and sets `agent_run_id` to the run that holds the questions. `app/core/secret_store.py`, `tests/unit/test_secret_store_encryption.py`, and `tests/integration/test_credentials_api.py` import `Credential`.

## Know these before you change a model

- A model change needs a new migration file in `app/migrations/versions/`. The existing files use sequential ids (`001` through `004`), and each sets `down_revision` to the previous id.
- The course migration test upgrades a populated SQLite schema. The `db` fixture in `tests/conftest.py` calls `Base.metadata.create_all` on in-memory SQLite. A model change without a migration can pass the tests and still fail on MySQL.
- Python-side `default=` values do not reach the database. Timestamp columns use `func.now()`. Revision 003 also uses a course ID default of 1 for legacy rows.
- `app/migrations/env.py` imports models from `app.models`. Importing that package runs `__init__.py`, which registers every model. A new model module must be imported in `__init__.py` and listed in `__all__`.
- Delete behavior has two layers. The ORM cascades `all, delete-orphan` from `Resource` to `ResourceItem` to `ResourceItemTag`, from `AgentRun` to `OutputItem`, and from `QuizAttempt` to `QuizAttemptQuestion`. The foreign keys use `ondelete="CASCADE"` for child rows, including `tool_calls`, and `ondelete="SET NULL"` for optional links. `tests/conftest.py` does not enable SQLite foreign keys, so `ondelete` rules do not run in tests.
- `ToolCall` has no ORM relationship on `AgentRun`. Deleting a run through the ORM relies on the database `CASCADE` to remove its tool calls.

## Code that uses this folder

- `app/core/ingestion/service.py` and `app/routers/resources.py` write and edit `Resource`, `ResourceItem`, and `ResourceItemTag`.
- `app/core/orchestrator.py` writes `AgentRun` and `OutputItem` and reads resource items and tags. `app/core/verifier.py` reads `ResourceItem`.
- `app/core/llm.py` writes `LlmCall`. `app/routers/costs.py` reads `LlmCall` and `AgentRun`.
- `app/routers/agents.py` reads `AgentRun` and `ToolCall`. `app/core/tool_loop.py` writes `ToolCall` rows, one per requested call.
- `app/core/secret_store.py` reads and writes `Credential`. `app/routers/credentials.py` reaches it only through `SecretStore`.
- `app/migrations/env.py` imports the models for Alembic autogenerate.
- Tests: `tests/conftest.py`, `tests/unit/test_orchestrator.py`, `tests/unit/test_costs.py`, `tests/unit/test_tools.py`, `tests/unit/test_secret_store.py`, `tests/unit/test_secret_store_encryption.py`, `tests/integration/test_credentials_api.py`, and `tests/unit/test_directory_ingestion.py`.
