# ADR-0010 · Course workspaces

- **Date** 2026-12-25
- **Status** Accepted
- **Code** `backend/app/database.py`, `backend/app/worker.py`, `frontend/src/lib/api.ts`

## Problem

One user needs independent materials, agent runs and practice history across
courses, including when two browser tabs or queued jobs overlap.

## Decision

Keep a shared catalog and one database. An HTTP session reads its course
from `X-Course-Id` and defaults to 1 for legacy clients. A job resolves its
course from the resource or run before opening an ORM session. The MCP
server reads `MCP_COURSE_ID`. A SQLAlchemy loader criterion scopes model
reads, including direct IDs and cost aggregates. A flush hook assigns the
owner on insert and rejects conflicting writes. Use one session per course.

## Rejected

One table set per course would duplicate migrations. Filtering only in UI
pages would leave background jobs, cache lookups and direct API reads
unscoped. A URL-bound course also lets two tabs operate independently.

## Consequences

Course 1 keeps previous data, Git clones and pin keys. Other courses have
separate clones and pin prefixes. GitLab credentials and provider settings
are shared. Unscoped SQL must be reviewed separately. The single-user app
has no authentication boundary between courses.

Course chat uses overlapping passages, keyword ranking and optional cached
OpenAI vectors. Only exact quotations from retrieved passages are eligible
for grounding verification. Unverified answers are replaced with a fallback.
Canvas imports are read-only and idempotent by remote assignment identity.
Calendar downloads are snapshots.
