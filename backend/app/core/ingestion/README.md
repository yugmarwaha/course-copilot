# backend/app/core/ingestion/

This folder turns a registered `Resource` into `ResourceItem` rows. A resource is a
local file or directory, a web URL, or a GitLab repo. Each item gets plain text, a
content hash, and tags from the fixed 11-tag vocabulary in `app/config.py`.
Ingestion runs as an RQ job on the "ingestion" queue (`app.worker.ingest_resource_job`).
When it finishes, it calls `resource_change_event` so the harness re-checks agents
whose tags changed.

## Ingestion runs in six steps

1. A router enqueues `worker.ingest_resource_job(resource_id)`. The job calls
   `service.ingest_resource(db, llm, resource_id)`.
2. `ingest_resource` sets `ingest_status = "ingesting"` and branches on `resource.kind`:
   - `file`: a directory goes to `_ingest_directory`. A single file goes through `extract.extract_file`, then `_ingest_single`.
   - `url`: the page goes through `extract.fetch_url`, then `extract.html_to_text`, then `_ingest_single`.
   - `repo`: `_ingest_repo` calls `repo_fetch.clone_or_pull`, `repo_fetch.repo_git_evidence`, and `repo_fetch.walk_repo`.
3. `_replace_items` deletes the old items and inserts the new ones. An item at a path
   that already had tags keeps those tags and its meta. The service does not
   classify that item again.
4. For every other item, `classifier.classify_item` makes one LLM call. `_apply_tags`
   stores the tags, and `_meta_from` stores `lecture_number` and `date`.
5. A URL item tagged `schedule` or `syllabus` goes to `_crawl_page`.
   `crawler.extract_links` finds the links without an LLM. `crawler.classify_links`
   then tags them in one batched LLM call. Each kept link becomes a new `Resource`
   with `discovered_from_id` set, and gets its own ingestion job.
6. On success, `ingest_status` becomes `"ready"`, and the service calls
   `resource_change_event(db, changed_tags)`.

## Files

| File | Responsibility |
|---|---|
| `service.py` | Entry point `ingest_resource`. Dispatches by kind, swaps items, applies tags, crawls pages, and fires the change event. |
| `classifier.py` | `classify_item` makes one LLM call per item and returns a `Classification` with tags, `lecture_number`, `date`, and `reasoning`. |
| `crawler.py` | `extract_links` parses HTML with BeautifulSoup and uses no LLM. `classify_links` makes one batched LLM call that maps each URL to a tag or `"skip"`. |
| `extract.py` | `extract_file` reads PDF and text files. `fetch_url` downloads with httpx. `html_to_text` strips markup. `content_hash` returns a SHA-256 hash. Text is cut at `MAX_CONTENT_CHARS`. |
| `repo_fetch.py` | Clones or pulls repos, and provides `walk_repo`, `repo_git_evidence`, and `local_clone_path`. Defines `DOC_SUFFIXES` and `SKIP_DIRS`. |
| `__init__.py` | Empty. |

## Know these before you change ingestion

- Every LLM call goes through `app/core/llm.py` with `purpose="classification"`. No code here calls a model directly.
- Tags stay inside the vocabulary. `TagEnum` comes from `TAG_VOCABULARY`. The crawler's `LinkTagEnum` comes from `LINK_TAGS` (`project-spec`, `reading`, `video`, and `reference`) plus `skip`. `_apply_tags` drops any other tag and logs a warning.
- A user's tag edits survive re-ingestion, as step 3 describes. The content still refreshes.
- Three things use no LLM: text extraction, link extraction, and repo files with no doc text. Those repo files get the `project-code` tag and `meta = {"git": evidence}`.
- `MAX_CONTENT_CHARS = 60_000` caps stored text. `CLASSIFY_CONTENT_CHARS = 8_000` caps the text sent to the classifier.
- `ingest_resource` catches every exception. It rolls back, sets `ingest_status = "error"` and `ingest_error`, logs the error, and does not re-raise. Directory and repo walks skip unreadable files.
- Directory ingestion follows the repo rules. It reads only `DOC_SUFFIXES` files and skips `SKIP_DIRS` and dot-paths. A directory with no readable files raises `ValueError`.
- File paths must exist inside the container. Mount host paths into both the `backend` and `worker` services.
- A repo with a `credential_ref` gets its token from `SecretStore(db).get` in `app/core/secret_store.py`. If no token is saved or the token can't be decrypted, `get` raises `SecretStoreError`. `ingest_resource` stores that message as `ingest_error`, and the message tells the user to save the token on the Resources page and re-ingest. Public repos clone without a token.
- `_git_env` passes the token as an `http.extraHeader` through `GIT_CONFIG_*` environment variables. The token never appears in the URL or the command arguments, and git error messages show `***` in its place. Never log or store the token.
- `_git_env` also sets `GIT_TERMINAL_PROMPT=0`, so git fails at once instead of waiting for a password that no one can type. When git reports a refused login, `clone_or_pull` raises a fix-it message instead of git's text. With a token, the message says GitLab rejected it and to replace it on the Resources page. Without one, it says the repo needs a login and to add it again as a private repo. Tests: `tests/unit/test_repo_fetch_errors.py`.
- Course 1 keeps its original `settings.repo_clone_dir/<slug>`. Other courses use `settings.repo_clone_dir/course-<id>/<slug>`. Re-ingestion runs `git pull --ff-only`.
- Each `git clone` or `git pull` may run for `settings.git_timeout_seconds` (default 120, env `GIT_TIMEOUT_SECONDS`). On a timeout, `clone_or_pull` raises a message that names the repo URL and the limit, and says to check the GitLab host and re-ingest. The message never contains the token. A timed-out clone can leave a partial `.git` folder, so `clone_or_pull` deletes the clone folder before it raises, and the next ingestion clones fresh. A timed-out pull keeps the existing clone. Tests: `tests/unit/test_repo_fetch_errors.py`.
- The crawler skips a link that is already registered as a `Resource.locator`.

## Code that uses this folder

- `app/worker.py`: `ingest_resource_job` calls `service.ingest_resource`.
- `app/routers/resources.py` enqueues ingestion on create, on upload, on a `PATCH` that changes the locator, and on `POST /resources/{id}/reingest`.
- `service._crawl_page` enqueues a job for each discovered resource.
- Tests: `tests/unit/test_directory_ingestion.py`, `test_crawler.py`, `test_repo_fetch_errors.py`, `test_secret_store.py`, `test_secret_store_encryption.py`, and `tests/integration/test_api.py`. `test_secret_store.py` tests the real behavior: `test_secret_store_round_trips_an_encrypted_token` and `test_private_repo_ingestion_reports_missing_token_instead_of_crashing`.
