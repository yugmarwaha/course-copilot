# ADR-0009: Pick the exam from the verified timeline and keep the pinned sheet in the browser

- **Date:** 2026-11-14
- **Status:** proposed
- **Code:** `backend/app/agents/cheat_sheet_agent.py`, the Cheat Sheet page

## Problem

`docs/cheat-sheet.md` describes an Exam Cheat Sheet: the student names an
exam, the agent collects key terms from the material before it, and the
student pins entries until one page is full. Five questions are open. How does
the agent know which exam and what date. What counts as "before" the exam.
How does it keep the sheet from growing without limit. Where do pins live.
What does "one page" mean on screen.

## Decision

- **Agent.** `cheat_sheet_agent`, with the manifest from the design note:
  `text_block`, `on_demand`, `cacheable=True`, tags `slides`, `reading` and
  `personal-notes`, upstreams `deadline_agent` and `concept_coverage_agent`. The timeline
  picks the exam, and the topic labels tell the second call which entries
  to favor.
  The request is `{"text": "cheat sheet for midterm 1"}`.
- **Two model calls, then the harness verifies.**
  1. *Pick the exam.* The model gets the request and the Deadline agent's
     verified timeline as a numbered list, and returns the number of the
     matching entry. A number outside the list cannot become an exam, so the
     model cannot invent one. No match raises an error that names the
     request, and the run fails with it.
  2. *Extract entries.* One call over the selected material returns at most 30
     entries. Each has a term, its definition, formula or fact, a `kind`, and
     a verbatim excerpt of 150 characters or fewer.
- **What counts as before.** Items whose `meta.date` is after the exam date
  are left out. Items with no date are kept, because the agent cannot tell.
  Metadata is read live, and the fingerprint already includes it.
- **Output.** `text_block`: `heading` is the term and `body` is the entry.
  Extra fields `kind` and `exam` (title and date) ride along. Malformed
  entries are left out, the verifier drops unsupported ones, and nothing is
  added in their place.
- **Untrusted text.** Resource text and the request go through
  `wrap_untrusted`, with `UNTRUSTED_NOTICE` in each prompt.
- **Page.** `/cheat-sheet` has a free-text box, a candidate list, and the
  sheet. The student pins and unpins entries, reorders them with drag and
  drop or with up and down buttons, and opens each entry's source through
  `SourceRefs`. **Copy** puts the sheet on the clipboard as plain text.
  **Print** prints only the sheet.
- **Pins live in the browser.** `localStorage` holds the pinned entries and
  their order, keyed by course, exam title and date (ADR-0010). An entry's key is its first source item id
  plus its excerpt, so pins survive a re-run that gives new row ids.
- **Size meter.** An entry takes `ceil(len(heading + body) / 95)` lines. A page
  holds 70 lines. The meter shows lines used of 70 and turns red above 70.
  Both numbers are constants in one place.

## Rejected

| Option | Why not |
|---|---|
| Let the model read the exam date from item text | The Deadline agent already extracts and verifies dates, and a second reading can disagree with it. |
| Exclude items with no date | Most notes have none, so the sheet would be nearly empty. |
| Store pins in the database | Needs a migration and three endpoints for a single-user, local app. |
| Measure the page with the browser's print layout | Differs by browser and printer, and cannot drive a live meter. |
| Build the sheet server-side from pins | The server would hold state the student can rebuild in seconds. |
| A new archetype | `text_block` already fits, as the design note says. |
| No cap on entries | Every entry costs one verification call. |

## Consequences

- The agent needs an exam entry in the Deadline agent's output. Without a
  schedule resource it fails with a message that says so.
- One request costs two generation calls plus up to 30 verification calls.
- Pins do not follow the student to another browser, and clearing site data
  removes them.
- Undated items may be after the exam. The page shows how many undated items
  it used.
