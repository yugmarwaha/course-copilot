# frontend/src/lib/

This folder holds two files. `api.ts` defines the TypeScript types for the backend
responses and the `api` object, which wraps every HTTP call the frontend makes. `cheatSheet.ts` holds the pure helpers for the Cheat Sheet page, described at the end of this file. The comment
at the top of `api.ts` says that the types mirror `backend/app/schemas/api.py`. Pages,
components, and archetype views import from `../lib/api`. Only `api.ts` calls `fetch`.

## The `api` object has twenty-three functions

| Function | Method and path it calls | Returns |
|---|---|---|
| `tags()` | GET `/api/tags` | `string[]` |
| `resources()` | GET `/api/resources` | `Resource[]` |
| `createResource(body)` | POST `/api/resources` | `Resource` |
| `uploadResource(files, title)` | POST `/api/resources/upload` | `Resource` |
| `deleteResource(id)` | DELETE `/api/resources/{id}` | `void` |
| `reingestResource(id)` | POST `/api/resources/{id}/reingest` | `Resource` |
| `bulkUpdateTags(resourceId, pathPrefix, tags)` | PUT `/api/resources/{resourceId}/bulk-tags` | `Resource` |
| `updateItemTags(itemId, tags)` | PUT `/api/resource-items/{itemId}/tags` | `ResourceItem` |
| `resourceItem(id)` | GET `/api/resource-items/{id}` | `ResourceItemFull` |
| `dashboard()` | GET `/api/dashboard` | `DashboardCard[]` |
| `triggerRun(agentId, payload?, force = false)` | POST `/api/agents/{agentId}/runs` | `AgentRun` |
| `agents()` | GET `/api/agents` | `Agent[]` |
| `runToolCalls(runId)` | GET `/api/runs/{runId}/tool-calls` | `ToolCall[]` |
| `run(runId)` | GET `/api/runs/{runId}` | `AgentRun` |
| `agentOutput(agentId)` | GET `/api/agents/{agentId}/output` | `AgentOutput` |
| `startQuizAttempt(runId)` | POST `/api/quiz/attempts` | `QuizAttempt` |
| `quizAttempts()` | GET `/api/quiz/attempts` | `QuizAttemptSummary[]` |
| `quizAttempt(id)` | GET `/api/quiz/attempts/{id}` | `QuizAttempt` |
| `submitQuiz(id, answers)` | POST `/api/quiz/attempts/{id}/submit` | `QuizReview` |
| `quizReview(id)` | GET `/api/quiz/attempts/{id}/review` | `QuizReview` |
| `costs()` | GET `/api/costs/summary` | `CostSummary` |
| `credentialStatus(ref)` | GET `/api/credentials/{ref}` | `CredentialStatus` |
| `saveCredential(ref, token)` | PUT `/api/credentials/{ref}` | `void` |

## The exported types match backend schemas

| Type | Backend schema |
|---|---|
| `SourceRef` | No schema in `api.py`. It is the shape of each entry in `payload.source_refs`. |
| `ItemPayload` | The `payload` dict on `OutputItemOut`. The TypeScript type requires `source_refs` and allows any other key. |
| `OutputItem` | `OutputItemOut` |
| `Manifest` | `ManifestOut` |
| `AgentRun` | `AgentRunOut`, with `verification_summary` typed as `items_total`, `items_dropped`, and `notes` |
| `DashboardCard` | `DashboardCard` |
| `Agent` | `AgentOut` |
| `AgentOutput` | No schema. `GET /api/agents/{agent_id}/output` returns a plain dict with `run` (an `AgentRun` or `null`) and `items` (the verified `OutputItem`s). |
| `ToolCall` | `ToolCallOut`. `status` is `ok`, `not_allowed`, `refused`, or `error`. |
| `ResourceItem` | `ResourceItemOut` |
| `Resource` | `ResourceOut` |
| `CostSummary` | `CostSummary`, with `by_agent` written inline instead of as `CostByAgent` |
| `ResourceItemFull` | No schema. `GET /api/resource-items/{item_id}` returns a plain dict. |
| `CredentialStatus` | `CredentialStatus` |
| `AgentOutput` | No schema. `GET /api/agents/{agent_id}/output` returns a plain dict with `run` and the verified `items`. |
| `QuizQuestion` | `QuizQuestionOut` |
| `QuizAttemptBase` | `QuizAttemptBase` |
| `QuizAttempt` | `QuizAttemptOut`. It has no correct answers and no sources. |
| `QuizSource` | `QuizSourceOut` |
| `QuizReviewQuestion` | `QuizReviewQuestionOut` |
| `QuizReview` | `QuizReviewOut` |
| `QuizAttemptSummary` | `QuizAttemptSummary` |

The interfaces keep the backend field names in snake_case. Each backend `datetime` field
has the type `string`.

## A non-2xx response throws an error

- Every function except `uploadResource` goes through the private helper `request<T>`. The helper sets `Content-Type: application/json`. If a caller passes `headers` in its `init` object, those headers replace the default.
- A non-2xx response throws an `Error` with the message `"<status> <statusText>: <body text>"`. `uploadResource` throws the same message from its own check.
- A 204 response resolves to `undefined`. `deleteResource` and `saveCredential` get a 204.
- `uploadResource` sends `FormData` with the fields `files`, `relative_paths`, and `title`. `relative_paths` is a JSON array that holds each file's `webkitRelativePath`, or its `name` when that path is empty. The function calls `fetch` directly, so the browser sets the multipart `Content-Type`.
- `triggerRun` sends `{ payload, force }` and replaces a missing `payload` with `null`. The backend route always returns status 202.
- `saveCredential` sends the token as `{ token }` in the request body, never in the URL. No endpoint returns the token, so the client has no function that reads it.
- Paths are relative, such as `/api/tags`. The Vite dev server proxies `/api` to `BACKEND_ORIGIN` with `changeOrigin: true`. When the `BACKEND_ORIGIN` environment variable is unset, `vite.config.ts` falls back to `http://backend:8000`, the backend's hostname inside docker compose. A comment in `vite.config.ts` says to set `BACKEND_ORIGIN=http://localhost:8000` when you run Vite outside compose.

## Callers handle errors in different ways

- `Dashboard.tsx` and `Resources.tsx` catch errors from `refresh` and store `String(e)` in an `error` state. `Resources.tsx` does the same for `createResource` and `uploadResource`.
- `CostPanel.tsx` and the `tags()` and `credentialStatus()` calls in `Resources.tsx` catch the error and ignore it.
- `Resources.tsx` catches an error from `saveCredential` and shows `String(e)` next to the token field.
- `SourceRefs.tsx` catches an error from `resourceItem` and shows "Could not load source."
- `Dashboard.tsx` does not catch errors from `triggerRun`. No caller catches errors from `updateItemTags`, `reingestResource`, `deleteResource`, or `bulkUpdateTags`.

## The client does not cover every endpoint

- The client has no function for `PATCH /api/resources/{resource_id}` or `GET /api/health`. Add those when a page needs them.
- `updateItemTags` sends only `tags`. The backend `ItemTagsUpdate` also accepts `meta`, but the client never sends it.

## Pages, components, and archetypes use this folder

- `pages/Resources.tsx` calls `resources`, `tags`, `createResource`, `uploadResource`, `updateItemTags`, `reingestResource`, `deleteResource`, `bulkUpdateTags`, `credentialStatus`, and `saveCredential`. It imports the `Resource` type.
- `pages/Dashboard.tsx` calls `dashboard` and `triggerRun`. It imports the `DashboardCard` type.
- `pages/AssignmentTracker.tsx` calls `agents`, `agentOutput`, `runToolCalls`, and `triggerRun`. It catches every error and shows `String(e)`: a load error and a **Check now** error in separate red boxes, and a tool-call error inside the trace. It reads `stale` from the `Agent` it finds. It imports the `Agent`, `AgentOutput`, `OutputItem`, `SourceRef`, and `ToolCall` types.
- `components/CostPanel.tsx` calls `costs` and imports the `CostSummary` type.
- `archetypes/SourceRefs.tsx` calls `resourceItem` to show a citation's source text. It imports the `SourceRef` type.
- `archetypes/registry.tsx` imports `ItemPayload`. `components/ItemTree.tsx` imports `ResourceItem`. The five archetype views import `SourceRef`.

## `errorDetail` turns a thrown error into text for the user

`api.ts` also exports `errorDetail(e)`. For an error that carries the backend's JSON body, it returns the `detail` string, for example "No exam on the course timeline matches 'midterm 9'." Otherwise it returns the error message. `Quiz` and `CheatSheet` both show errors through it.

## `cheatSheet.ts` holds the Cheat Sheet page's logic

These functions have no React in them, so the page only wires them to state. The design is in `docs/decisions/ADR-0009-cheat-sheet.md`.

| Export | What it does |
|---|---|
| `LINES_PER_PAGE`, `CHARS_PER_LINE` | The size meter constants: 70 lines of 95 characters. |
| `entriesFromItems(items)` | Turns agent output items into `Entry` objects in output order. It skips an item with no citation and keeps the first of two items with the same key. |
| `entryKey(refs)` | The first source item id plus its excerpt. The key stays the same when the agent runs again, so a pin survives a new run. |
| `examFromItems(items)` | Reads the `exam` extra field (`title`, `date`, `items_used`, `undated_items`) from the first item. |
| `entryLines(entry)`, `sheetLines(entries)` | An entry takes `ceil((heading + body characters) / 95)` lines, at least 1. |
| `reorder(list, from, to)` | Returns a new list with one item moved. An index out of range returns the same list. |
| `reorderPinned(pinned, shown, from, to)` | Moves a shown entry to another shown entry's place. It looks up both by key, so a stale pin left by a re-run can't shift which entry moves. The page uses it for Up, Down and drag. |
| `pinnedEntries(entries, keys)` | The pinned entries in pin order. A key whose entry no longer exists is skipped. |
| `sheetText(entries)` | One `heading: body` line per entry, for the Copy button. |
| `storageKey(exam)`, `loadPins(key)`, `savePins(key, pins)` | Pins live in `localStorage` under `cheat-sheet:<title>|<date>`. Every access is wrapped in `try`, so blocked storage means pins last only for the visit. |
