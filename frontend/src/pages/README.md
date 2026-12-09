# frontend/src/pages/

Each file in this folder is one top-level page of the app. A page is a named React component export, such as `export function Dashboard()`. `App.tsx` imports every page by hand and gives it a route. This folder has no automatic discovery like `backend/app/agents/`, so a page without a `Route` in `App.tsx` is unreachable.

Besides Dashboard and Resources, the app has Assignment Tracker, Quiz, and Cheat Sheet pages (the Cheat Sheet design is in `docs/custom-agent.md`). The GitLab token entry UI lives on the `Resources` page.

## Pages

| Page | File | Route | What the user does there | API calls |
|---|---|---|---|---|
| `Dashboard` | `Dashboard.tsx` | `/` | The user reads one card per agent, filters timeline items by week, and presses **run** to force a fresh run. | `api.dashboard()`, `api.triggerRun(agentId, undefined, true)` |
| `AssignmentTracker` | `AssignmentTracker.tsx` | `/assignments` | The user reads one card per assignment that `repo_progress_agent` tracks, expands a card to see its repo evidence, sources, and the run's tool-call trace, and presses **Check now** to force a fresh run. | `api.agents()`, `api.agentOutput("repo_progress_agent")`, `api.runToolCalls(runId)`, `api.triggerRun("repo_progress_agent", undefined, true)` |
| `Resources` | `Resources.tsx` | `/resources` | The user adds a URL, a file, a folder, or a GitLab repo, saves the GitLab token for private repos, edits tags, re-ingests, and deletes resources. | `api.tags()`, `api.resources()`, `api.createResource()`, `api.uploadResource()`, `api.updateItemTags()`, `api.bulkUpdateTags()`, `api.reingestResource()`, `api.deleteResource()`, `api.credentialStatus("gitlab-pat")`, `api.saveCredential("gitlab-pat", token)` |

| `Quiz` | `Quiz.tsx` | `/quiz` | The student types one free-text request, waits for the agent, answers the questions, submits, and reviews the score. | `api.triggerRun("quiz_agent", {text})`, `api.run()`, `api.startQuizAttempt()`, `api.quizAttempts()`, `api.quizAttempt()`, `api.submitQuiz()`, `api.quizReview()`, `api.resourceItem()` through `SourceRefs` |
| `CheatSheet` | `CheatSheet.tsx` | `/cheat-sheet` | The student types an exam, waits for the agent, pins entries to a one-page sheet, reorders them, and copies or prints the sheet. | `api.agentOutput("cheat_sheet_agent")`, `api.triggerRun("cheat_sheet_agent", {text})`, `api.run()`, `api.resourceItem()` through `SourceRefs` |

- `Dashboard` renders each item through `getRenderer(card.manifest.output_archetype)` from `archetypes/registry.tsx`. It falls back to `UnknownArchetype` when no renderer exists. It never checks which agent made a card.
- The week filter applies only to `timeline_item` cards. It reads `item.payload.date` and treats Monday as the first day of the week. An item whose date does not parse stays visible.
- `Dashboard` shows a **stale** badge, the error of a failed last run, and a footer when `verification_summary.items_dropped` is above zero. It also renders `CostPanel` at the bottom.
- `Resources` sends `credential_ref: "gitlab-pat"` only when the kind is `repo` and the **Private repo** box is checked. The box starts checked.
- When the kind is `repo` and **Private repo** is checked, `Resources` shows a token panel. The panel says whether a GitLab token is saved and has a password field and a **Save token** button. When a token is already saved, the button reads **Replace token**. After a save, the page clears the field and tells the user to re-ingest any private repo that failed. The page never shows a saved token, because no endpoint returns it.
- `AssignmentTracker` does not use the archetype registry. It renders the `status_item` payloads itself: `label`, a badge for `state` (`done` green, `on_track` blue, `behind` red, `not_started` gray, any other value gray, a missing value shown as "unknown"), the due date, and `detail`. The due date is `payload.due_date`, or else the `due_date` in the first `source_ref` evidence that has one. **Show details** (with `aria-expanded` and `aria-controls`) reveals the evidence of each `source_ref` that has one (`repo`, commit lines, paths, `quote`, "Checked …" when `checked` is a string, `as_of`), the `SourceRefs` citation buttons, and the tool-call trace of the run that made the card.
- The trace, "Tool calls for run #N", comes from `api.runToolCalls()` for the run that `api.agentOutput()` returns: step, tool name, args, a colored `status` badge, and `result_preview`. That route resolves a cache hit to the run it reused, so the trace matches the cards. Each card's details show it with a note that one run checks every assignment, so the trace covers all of them. It loads the first time a card is opened, and again each time the card reopens. When the run has zero cards, a run-level section below the empty-state text shows the same trace instead. When `latest_run` failed and is not that run, a separate section, "Tool calls for failed run #N", shows the failed run's trace, because tool rows are saved even when a run fails. Each trace shows its own load error.
- **Check now** sets a `submitting` flag before it calls `triggerRun` with `force` set, then calls `refresh()`. The button reads **Starting…** and is disabled only while that request is in flight, so a double click sends one run and a run stuck in `queued` or `running` never locks the button. There is no separate run poll. The 5-second refresh reads `latest_run.status`, and an `aria-live="polite"` line says "Run #N is <status>" while it is not `succeeded` or `failed`.
- `AssignmentTracker` shows "Loading…" before the first response, an amber note when the agent is `stale` (its inputs changed since the last run, so the user should press **Check now**), a notice when `repo_progress_agent` is not registered, a red box with the failed run's error when `latest_run` failed (even when older cards still show), "No output yet" when no run has succeeded, and an explanation when a run succeeded with zero cards (cards cover deadlines from the past week through the next 30 days, with proof from the repo). It also shows the dropped-cards footer and the run id of the cards.
- A resource with exactly one item shows `TagChips` inline and a content preview when the user expands it. An expanded resource with more than one item shows `ItemTree`. An expanded resource with no items shows "no items yet".

## App.tsx holds the nav links and the routes

`main.tsx` wraps `App` in a `BrowserRouter` from react-router-dom version 6. `App.tsx` lists each page twice:

- The `<nav>` header has one `NavLink` per page, styled by `navClass`. The `/` link sets `end` so that it is not active on every route. A comment in the header says that new pages register their links there.
- The `<Routes>` block inside `<main>` has one `<Route path=... element={...} />` per page.

The header also holds `ThemeToggle`, which flips the `dark` class on `<html>` and saves the choice in `localStorage`.

## Quiz moves through four stages

`Quiz` keeps a `stage` of `ask`, `waiting`, `taking`, or `review`. Tailwind classes and the dark theme match the other pages.

- `ask`: a textarea, with no topic or count pickers, and a **Make quiz** button that stays disabled while the box is empty. Below it, **Past attempts** lists `api.quizAttempts()`. A finished attempt opens its review. An unfinished one reopens for answering.
- `waiting`: the page calls `api.triggerRun("quiz_agent", {text})` and then polls `api.run(runId)` every 2 seconds. On `succeeded` it calls `api.startQuizAttempt(runId)`. On `failed` it returns to `ask` and shows the run's `error`, for example "No course material matched 'unit 7'". A cache hit is already `succeeded`, so the wait ends at once. **Cancel** stops polling.
- `taking`: radio buttons for each question. The **Submit answers** button always works, and the page says how many questions are unanswered and that they count as wrong. When `count_note` is set, an amber notice says the quiz was capped at 25 questions. When `shortfall` is above zero, an amber notice says "N of M requested questions could be verified" and lists the drop reasons. The page holds no correct answers at this point, because the server sends none.
- `review`: the score, the same shortfall notice, and a toggle between all questions and wrong answers only. Each question shows the correct choice in green and the student's wrong choice in red. The cited source title and a `SourceRefs` button open the excerpt in context.
- The page shows the backend's `detail` text for an error and falls back to the raw message. It never calls `fetch`.

## CheatSheet moves through three stages

`CheatSheet` keeps a `stage` of `loading`, `ask`, `waiting`, or `sheet`. The logic is in `lib/cheatSheet.ts`.

- On arrival the page calls `api.agentOutput("cheat_sheet_agent")`. If the agent has verified output, the page shows that sheet at once. Otherwise it shows the request box.
- `waiting`: the page calls `api.triggerRun` and polls `api.run(runId)` every 2 seconds, then loads the output. A failed run returns to `ask` with the run's error, for example "No exam dates were found." A succeeded run with no verified entry shows how many were dropped.
- `sheet`: the exam title and date, a note on how many undated items the agent used, and an amber notice when `items_dropped` is above zero. Two columns follow. **Candidates** lists unpinned entries with **Pin to sheet** and a source button. **Your sheet** lists pinned entries with Up, Down, and Unpin buttons, and entries can also be dragged into order.
- The size meter shows lines used of 70 and turns red above 70, with "Over by N lines". The page does not block pinning past the limit.
- **Copy** writes `heading: body` lines to the clipboard. **Print** calls `window.print()`. `App.tsx` hides the header with `print:hidden`, and the page hides everything except the sheet, so only the pinned entries print.
- Pins and their order are saved in `localStorage` for each exam. They survive a reload and a new run. They are not shared between browsers.

## Pages poll the API every 5 seconds

`Quiz` and `CheatSheet` do not use this loop. They poll only while a run is `waiting`. `Dashboard`, `Resources`, and `AssignmentTracker` define a `refresh` function with `useCallback`, call it once on mount, and repeat it with `setInterval(refresh, 5000)`. The effect clears the timer on unmount. After each API write, a page calls `refresh()` again instead of patching local state. `Resources` loads the tag vocabulary with `api.tags()` and the token status with `api.credentialStatus("gitlab-pat")` once on mount and does not poll them. `CostPanel` polls `api.costs()` every 10 seconds on its own.

`Dashboard` and `Resources` keep errors in an `error` state. `Dashboard` shows the error in a red box above the cards. `AssignmentTracker` keeps a load error and a **Check now** error in separate states, so the 5-second refresh never clears a **Check now** error, and shows each in a red box above the cards. `Resources` shows it as red text inside the **Add a resource** form.

The shipped pages make every call through the `api` object in `lib/api.ts` and never call `fetch` directly. That object fetches relative `/api/...` paths. In development, `vite.config.ts` proxies `/api` to `BACKEND_ORIGIN`, which defaults to `http://backend:8000`.

## Add a page in three edits

Route names for the planned pages are not decided yet. The steps below use `/quiz` and `Quiz` only as an example.

1. Create `<Name>.tsx` in this folder and export a named component, such as `export function Quiz()`.
2. In `App.tsx`, import the component and add a route inside `<Routes>`, for example `<Route path="/quiz" element={<Quiz />} />`.
3. In `App.tsx`, add a link at the student-pages comment, for example `<NavLink to="/quiz" className={navClass}>Quiz</NavLink>`.

If the page needs a new endpoint, add a method and its response type to `api` in `lib/api.ts`. `Dashboard` shows agent output through `getRenderer`, so it displays any registered archetype without page changes.

For UI beyond the archetype renderers, `docs/harness.md` section 2 allows one new archetype. The team registers the renderer with `registerArchetype()` in `archetypes/registry.tsx`. The same section requires the five shipped archetypes to keep rendering exactly as before. A page can also build its own components instead.

`tsconfig.json` sets `strict`, `noUnusedLocals`, and `noUnusedParameters`. Run `npx tsc --noEmit` from `frontend/` to type-check a new page.

## Only App.tsx imports these pages

- `src/App.tsx` imports `Dashboard`, `Resources`, `AssignmentTracker`, `Quiz`, and `CheatSheet` and is the only file that imports from `pages/`.
- The pages use `lib/api.ts`, `archetypes/registry.tsx`, and the components `CostPanel`, `TagChips`, and `ItemTree` in `components/`. `AssignmentTracker`, `Quiz`, and `CheatSheet` also use `SourceRefs` from `archetypes/`, and `CheatSheet` uses `lib/cheatSheet.ts`.
- `backend/app/routers/dashboard.py` returns one card per agent whose manifest sets `dashboard_widget=True`. A new agent with that flag therefore appears on `Dashboard` with no frontend change.
