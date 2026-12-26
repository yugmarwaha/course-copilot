# Database migrations

The backend runs Alembic on startup before serving requests. Its working
directory is `backend/`. The worker and API share the MySQL database.
Back up your data before an upgrade and restart workers after code changes.

| Revision | Effect |
|---|---|
| 001 | Resources, tags, runs, output, usage, credentials and quiz history |
| 002 | Tool-call traces |
| 003 | Seeds course 1 as My course, then adds an indexed course foreign key to nine existing tables. The original data retains its IDs. |
| 004 | Adds study tasks, flashcards, chat turns and passage vectors |

The credential table stays account-wide. A downgrade from 004 drops study
records. Revision 003 refuses a downgrade with multiple courses to avoid
mixing their data. Restore a backup when rolling back a populated installation.

Run `docker compose exec backend alembic current` to check the applied
revision. For a new revision, import the models in `app/models/__init__.py`,
set the previous revision as the parent and test both a clean install and
an upgrade. The migration test in `tests/integration/test_courses.py` creates
a populated SQLite database at 002 and checks every model column at head.
Other tests generally use `Base.metadata.create_all` and skip Alembic.
