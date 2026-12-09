# ADR-0005: Ground Repo Progress status in what the tools returned

- **Date:** 2026-11-08
- **Status:** accepted
- **Code:** `backend/app/agents/repo_progress_agent.py`

## Problem

The Repo Progress agent reports, for each assignment, whether the team is on
track. The model picks what to look at in the repo through the tool loop. It
can invent a commit or misread a file, and a repo file can try to steer it.
Each status must rest on what the tools returned and relate to a Deadline
agent due date. The verifier's judge sees the payload and, for each
`source_ref`, `json.dumps(evidence)`. It never sees the repo files.

## Decision

- **Manifest.** `required_resource_tags=["project-code"]`,
  `optional_upstream_agents=["deadline_agent"]`, archetype `status_item`, and
  `tools=["list_files", "read_file", "git_log"]`, which the tool loop requires.
  `trigger="on_resource_change"`, because a repo re-ingest means the code
  changed. `dashboard_widget=False`, because the Assignment Tracker page shows
  it. `cacheable=True`: on this trigger the cache rarely hits, and **Check
  now** forces a fresh run, so caching costs nothing.
- **Database, read only.** The agent reads `Resource.credential_ref` through
  `ctx.llm.db`. `clone_or_pull` then reads the `credentials` table through
  `SecretStore` on the same session. The agent never adds rows, commits, or
  rolls back. This breaks the rule in `docs/harness.md` that agents never
  touch the database. It must use the repo-fetch path with `SecretStore`,
  `ResourceItemView` has no `credential_ref`, and the alternative is a core
  change.
- **Repos.** The agent pulls each `project-code` repo with `clone_or_pull`.
  A repo whose pull fails is skipped, and its cleaned error is logged. If no
  repo produced a card and any pull failed, the run fails with the collected
  messages. A broken team repo is never hidden behind a working lecture repo.
- **Deadlines.** The agent reads `ctx.upstream.get("deadline_agent", [])` and
  keeps deadlines from 7 days before today to 30 days after. "Today" comes
  from one function that tests can pin. It uses `date.today()` with no time
  zone handling. A deadline whose first `source_ref` has no non-empty
  `excerpt` is skipped and never numbered, because every card copies that
  excerpt.
- **Two steps.** `run_tool_loop` with `max_steps=8` investigates. Then one
  `ctx.llm.generate` call with a response schema writes the cards. That call
  gets the findings and a numbered digest of the loop's `ok` results: each
  `git_log` line as `C1`, `C2`, and so on, and each listed or read file as
  `F1`, `F2`, and so on, with file text capped at 2,000 characters per file.
  A dotfile, such as `.env`, gets an id and its path, but its text is never
  stored and shows as `(text withheld)`. The prompt tells the model that
  `detail` must state only what the cited commit lines, paths, and quote show,
  because the verifier sees nothing else. Both enter through `wrap_untrusted`, and the prompt includes
  `UNTRUSTED_NOTICE`. If the loop hits `step_limit` with empty findings, the
  structuring step still runs from the digest.
- **Evidence by index.** The schema returns `deadline_index`, `state`,
  `detail`, `commit_ids`, `file_ids`, and an optional `quote`. The agent
  copies the exact commit lines and paths from the digest and drops unknown
  ids. It keeps a quote only if the quote appears in that file's `read_file`
  text after the verifier's whitespace and case normalization. A quote is at
  most 150 characters. A dotfile has no stored text, so a quote never comes
  from one.
- **Proof in the evidence dict.** Because the judge sees only the evidence
  dict, the dict carries the proof: the kept commit lines, the paths, the
  quote, `repo` (the repo's locator, so the judge and the user see which
  repo), `as_of` (today), and `due_date`. A `not_started` card with no proof
  carries absence evidence instead, such as
  `{"checked": "last 20 commits, 14 files"}`. Absence evidence needs a real
  check: if the digest has no commits and no files, the card is dropped. Any
  other card without proof is dropped too.
- **Source refs.** Each card copies the deadline payload's first `source_ref`
  (`resource_item_id` and `excerpt`). The verifier does not enforce the
  excerpt. It tells the judge whether the excerpt is present verbatim in the
  cited item, and the judge decides. The excerpt grounds `label` and
  `due_date`. The repo evidence cites the
  `project-code` item at its path, else the repo's first `project-code` item.
- **Payload.** Each card is a `status_item` with `label` (the deadline
  title), `detail`, `state` and `due_date`. `status_item` allows extra
  fields, so `due_date` needs no schema change.
- **States.** `done`, `on_track`, `behind`, and `not_started`.
- **Deadline index.** Within one repo, the agent keeps the first card per
  deadline and drops an invalid index. Across repos, it keeps one card per
  deadline. A card with proof (commits, paths, or a quote) beats an
  absence-only `not_started` card. Otherwise the card from the first repo
  wins. The prompt asks only for assignments this repo is for.
  With no repo or no deadlines in the window, the agent returns no cards.

## Rejected

| Option | Why not |
|---|---|
| `trigger="on_upstream_update"` | New commits would never trigger a run. |
| `cacheable=False` | Switches off the required cost optimization with no freshness gain. |
| Read the existing clone without pulling | It can be days old or missing, and it must use the repo-fetch path. |
| Fall back to the old clone when a pull fails | Shows stale progress as current. |
| Fail the run when any one repo fails | A lecture repo tagged `project-code` would block every card. |
| Ask the loop for JSON directly | Models often wrap or break JSON, so runs would fail. |
| Match model-written hashes and paths against the trace | The model paraphrases and truncates. The numbered digest removes the guessing. |
| A "report" tool | The manifest may list only the three repo tools. |
| Cite only repo evidence | Nothing grounds `label` and `due_date`, so the judge drops the card. |
| Match labels to deadline titles by text | Small wording changes drop real cards, and fuzzy matching can pick the wrong deadline. |
| An `at_risk` state | The judge can't verify a prediction from tool evidence. |

## Consequences

- Each repo costs up to 8 model calls in the loop and one structuring call.
  The loop runs at most 8 tool calls. It stops at the eighth without asking
  the model again, so a final answer always comes within 8 model calls. Each card then costs up to two
  verifier calls, because the verifier retries a failed judgment once.
- Cards without proof are dropped, so no cards can mean the model found
  nothing it could prove.
- The agent is the only one that reads the database, and it only reads.
- A run can take longer than RQ's 180-second default and would then fail.
  `queue.enqueue` passes `job_timeout_seconds` (900 by default).
- `clone_or_pull` stops git after `git_timeout_seconds` (120 by default). A
  timed-out first clone is deleted, so the next pull starts clean.
- Known limits:
  - A deadline-only change doesn't re-run this agent, because propagation
    re-runs only `on_upstream_update` agents. The cards catch up on the next
    repo re-ingest or **Check now**.
  - A force-push to the remote breaks `git pull --ff-only` for that repo.
  - The design assumes the single RQ worker that `docker-compose.yml` runs.
  - The Assignment Tracker page needs its own badges for the four states.
