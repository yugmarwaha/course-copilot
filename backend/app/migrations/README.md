# backend/app/migrations/

This folder is the Alembic environment for the app database. `backend/alembic.ini` points
at it with `script_location = app/migrations`. The two files in `versions/` create the ten
tables that the models in `app/models/` describe.

## The folder holds the Alembic setup and two migrations

- `env.py` imports the models from `app.models` and sets `target_metadata` to `Base.metadata`. It reads the database URL from the `DATABASE_URL` environment variable. It runs in offline mode and in online mode.
- `script.py.mako` is the template that `alembic revision` uses for a new file.
- `__init__.py` is empty.
- `versions/` holds one Python file per revision.

| Revision | File | What it creates |
|---|---|---|
| `001` | `versions/001_initial_schema.py` | Creates `resources`, `resource_items`, `resource_item_tags`, `agent_runs`, `output_items`, `llm_calls`, `quiz_attempts`, `quiz_attempt_questions`, and `credentials`. `downgrade()` drops them in reverse order. |
| `002` | `versions/002_tool_calls.py` | Creates `tool_calls` with an index on `agent_run_id` and a `CASCADE` foreign key to `agent_runs`. `downgrade()` drops it. |

## The backend runs migrations at startup

`_migrate_with_retry()` in `app/main.py` loads `alembic.ini` from the current directory and calls `command.upgrade(config, "head")`. It tries 30 times, 2 seconds apart, so that a fresh MySQL container has time to start. The `lifespan` handler skips this step when `app_env` is `test`.

To run migrations by hand, run `alembic upgrade head` inside `backend/`. Alembic looks for `alembic.ini` in the current directory, and the repo root has no `alembic.ini`.

## Add a migration with standard Alembic commands

The repo has no script for this task. The steps below use standard Alembic commands that match the existing numbering.

1. Change or add the model in `app/models/`. To make a new model visible to `env.py`, import it in `app/models/__init__.py`.
2. Inside `backend/`, run `alembic revision -m "short description" --rev-id 003`. Without `--rev-id`, Alembic picks a random hex id.
3. Check the file name. `alembic.ini` sets no `file_template`, so Alembic uses its default `<rev>_<slug>.py`, which gives `003_short_description.py`.
4. Check that `down_revision` is `"002"`.
5. Write `upgrade()` and `downgrade()` with `op.create_table`, `op.add_column`, and similar calls.
6. Run `alembic upgrade head`.

`env.py` sets `target_metadata`, so `alembic revision --autogenerate` can compare the models with the database.

The two existing files differ from what `alembic revision` writes from `script.py.mako`. They use short sequential ids, they lack the `# revision identifiers` comment, their `Create Date` holds a date with no time, and they have no autogenerate comment markers.

## Know these facts before you change a migration

- Tests do not run migrations. The `db` fixture in `tests/conftest.py` calls `Base.metadata.create_all` on in-memory SQLite, so a missing or wrong migration still passes `pytest`.
- `env.py` overwrites `sqlalchemy.url` with `os.environ.get("DATABASE_URL", "")`. That call replaces the URL that `app/main.py` sets from `get_settings().database_url`. `env.py` does not read `.env`, so a run outside Compose needs `DATABASE_URL` in the process environment. Without it, the URL is empty and the upgrade fails. Compose passes `DATABASE_URL` to the backend through `env_file: .env`, and `.env.template` defines it.
- `resource_items.content_text` uses `sa.Text().with_variant(sa.Text(2**24), "mysql")`. MySQL gets a larger text type than plain `TEXT`, and SQLite gets plain `TEXT`.
- The `onupdate=sa.func.now()` argument on `updated_at` adds nothing to the table DDL. The database does not change `updated_at` on its own. The ORM sets it through the `onupdate` on the model.
- In `001`, every `created_at` and `updated_at` column is nullable. The models declare these columns as `Mapped[datetime]`, so `create_all` in tests makes them `NOT NULL`. In `002`, `tool_calls.created_at` is `nullable=False`, which matches its model.
- `env.py` lists the models by name in its import, and that list omits `ToolCall`. The import still registers `ToolCall`, because `app/models/__init__.py` imports it.

## Other code uses this folder

- `backend/alembic.ini` sets `script_location` to this folder and leaves `sqlalchemy.url` empty.
- `app/main.py` runs the upgrade to `head` from `_migrate_with_retry()` at startup.
- `docker-compose.yml` relies on that startup step for a fresh database, as its comment on the `backend` service states.
- `app/models/` and `app/database.py` supply `Base.metadata` to `env.py`.
