# ADR-0008: Parse and resolve the quiz request inside the agent, and score on the server

- **Date:** 2026-11-12
- **Status:** accepted
- **Code:** `backend/app/agents/quiz_agent.py`, `backend/app/routers/quiz.py`, the Quiz page

## Problem

A student types one sentence ("Quiz me on all content in unit 1 with 20
multiple choice questions"). The agent must turn it into grounded questions.
Four things can go wrong: a named scope such as "unit 1" matches the wrong
material, a question has no support in the material, the quiz quietly has
fewer or more questions than asked, and an old cached quiz is served after the
student edits a resource's lecture number or date.

## Decision

- **Agent.** `quiz_agent`: `qa_item`, `on_demand`, `cacheable=True`. Upstreams
  are `deadline_agent` and `concept_coverage_agent`. Tags are `personal-notes`,
  `slides` and `reading`. The request is `{"text": "..."}`.
- **Three model calls, then the harness verifies.**
  1. *Parse.* Extract `{scope, count, format}` from the text. The count is
     clamped to 1–25 and defaults to 10. A request for more than 25
     sets `count_note`, which the Quiz page shows. The formats are multiple choice and
     true/false. Any other format becomes multiple choice.
  2. *Resolve.* Give the model the scope, the upstream timeline and topics,
     and a list of candidate items with their **current** title, tag,
     `lecture_number` and `date`, but not their text. It returns item ids.
     Code keeps only ids that are in the candidate list. An "all" scope uses
     every candidate.
  3. *Generate.* One call for exactly `count` questions from the chosen items.
     Each question cites at least one `resource_item_id` with a verbatim
     excerpt, and carries `topic` and `quiz_scope` (the parsed request and the
     item ids) as extra fields. Malformed questions are left out and extras
     are trimmed to `count` before verification.
- **Untrusted text.** Resource text and the student's sentence reach every
  prompt only through `wrap_untrusted`, with `UNTRUSTED_NOTICE` in the prompt.
- **No padding.** The agent asks for exactly `count`. The harness drops
  questions the verifier rejects. The page shows "17 of 20 requested questions
  could be verified" with the drop reasons from `verification_summary`.
- **No match is an error.** If a named scope resolves to no items, the agent
  raises, so the run fails with "no course material matched 'unit 7'". It does
  not fall back to all material.
- **Cache must see metadata.** `compute_fingerprint` in `orchestrator.py`
  adds each item's `meta` to the hash. Today only the id and `content_hash`
  count, so editing a lecture number would still hit the cache.
- **Attempts.** `routers/quiz.py` adds three endpoints. `POST /api/quiz/attempts`
  takes a run id, copies its verified questions into `quiz_attempt_questions`
  and returns them without `correct_index`. `POST .../{id}/submit` takes the
  answers, scores them on the server, and stores `student_answer_index`,
  `is_correct`, `score` and `completed_at`. `GET .../{id}` returns the review
  with each question's `source_refs`.

## Rejected

| Option | Why not |
|---|---|
| The router parses the request | The brief says parsing belongs to the agent, and it would cost a second model call. |
| Let the model choose scope from item text | Reads every item in full, and ignores the metadata the student can edit. |
| Match "unit N" with a regex on titles | Unit boundaries live in the schedule, not in file names. |
| Ask for extra questions and trim to `count` | About 25% more cost, and it hides how many failed verification. |
| Fall back to all material for an unknown scope | The quiz would not match the request, and nothing would say so. |
| Score in the browser | The page would need `correct_index` before the student answers. |
| Add a new archetype for quizzes | `qa_item` already fits, and archetype changes are limited. |

## Consequences

- One quiz request makes at least three generation calls plus one verification
  call per question, and it may run stale upstream agents first (ADR-0007).
- The fingerprint change makes every cached run stale once after deploy.
  Resource edits that only change `meta` now invalidate caches, which is the
  intended behavior.
- A quiz that loses questions is shorter than asked. The page says so.
- Still open: whether the verifier's two-attempt policy is too strict for
  multiple choice questions with plausible wrong choices.
