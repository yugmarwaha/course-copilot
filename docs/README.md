# docs/

This folder holds the project's written records. Use the table to decide what
to read for the task in front of you.

## Read the file that matches your task

| File | What it is | Read it when |
|---|---|---|
| `impact.md` | Short résumé evidence | You need reproducible engineering metrics |
| `decisions/ADR-0010-course-workspaces.md` | Course ownership across processes | You change storage, workers, retrieval or course selection |
| `harness.md` | The harness contract: the agent manifest, the output archetypes, the run lifecycle, and the extension points | You change an agent or anything in `backend/app/core/` |
| `cheat-sheet.md` | The design note for the Exam Cheat Sheet agent | You build the cheat-sheet agent or its page |
| `decisions/` | One short record per design decision: the problem, the choice, and the rejected options | You change code that a decision covers, or you make a new design choice |

## Other docs

- The root `CLAUDE.md` gives the project rules that every Claude Code session loads.
- Each code folder has a `README.md` that explains that folder's code.

## Keep these files current

- Add a record to `decisions/` for each design choice that someone might later question, and add it to `decisions/README.md`.
