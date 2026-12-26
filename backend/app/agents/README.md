# backend/app/agents/

Each module in this folder is one agent. A module defines a `MANIFEST` (an
`AgentManifest` from `app/core/manifest.py`) and a `run(ctx)` function.
`app/core/registry.py` finds and registers every module here, so adding a file is
the only registration step. A new agent runs with no edits to `app/core/`.

## Five agents

| File | `agent_id` | Reads (tags) | Upstream | Archetype | Trigger |
|---|---|---|---|---|---|
| `deadline_agent.py` | `deadline_agent` | `schedule`, `project-spec` | none | `timeline_item` | `on_resource_change` |
| `concept_coverage_agent.py` | `concept_coverage_agent` | `syllabus`, `project-spec`, `slides`, `reading`, `personal-notes` | none | `status_item` | `on_resource_change` |
| `repo_progress_agent.py` | `repo_progress_agent` | `project-code` | `deadline_agent` (optional) | `status_item` | `on_resource_change` |
| `quiz_agent.py` | `quiz_agent` | `personal-notes`, `slides`, `reading` | `deadline_agent`, `concept_coverage_agent` | `qa_item` | `on_demand` |
| `cheat_sheet_agent.py` | `cheat_sheet_agent` | `slides`, `reading`, `personal-notes` | `deadline_agent`, `concept_coverage_agent` | `text_block` | `on_demand` |

- `deadline_agent` makes one LLM call over all items. It returns one `timeline_item` for each dated event, with `date`, `title`, and `description`.
- `concept_coverage_agent` makes two LLM calls. The first lists topics from `syllabus` and `project-spec` items. The second checks each topic against `slides`, `reading`, and `personal-notes` items. It returns one `status_item` per topic, with an extra `state` field set to `covered` or `upcoming`.
- Both agents set `cacheable=True` and `dashboard_widget=True`.
- `quiz_agent` reads the request `{"text": "..."}` and makes up to three generation calls. The first parses `{scope, count, format}`. The second maps a named scope to item ids, using the upstream timeline and topics and each item's current `lecture_number` and `date`. The third writes exactly `count` questions, and the count is clamped to 1 to 25 (default 10). A request for more than 25 sets `quiz_scope.count_note`, which tells the student the quiz was capped. It raises `QuizError` for a blank request, no material, or a scope that matches nothing, so the run fails with that message. It leaves out malformed questions and trims extras, and the verifier drops unsupported ones, so a quiz can be shorter than asked. Each question carries the extra fields `topic` and `quiz_scope` (`text`, `scope`, `all_material`, `count`, `format`, `resource_item_ids`). All resource text and the request go through `wrap_untrusted`. Tests: `tests/unit/test_quiz_agent.py`. Design: `docs/decisions/ADR-0008-quiz-agent.md`.
- `cheat_sheet_agent` reads the request `{"text": "cheat sheet for midterm 1"}` and makes two model calls. The first receives the Deadline agent's timeline as a numbered list and returns the number of the matching entry. A number outside the list, or a missing timeline, raises `CheatSheetError`, so the run fails with that message. Code then keeps the slides, readings and notes whose `meta.date` is on or before the exam date, and keeps items with no readable date. The second call returns up to 30 entries, each with a term, text, `kind` and a verbatim excerpt. It also receives the Concept Coverage topic labels, wrapped, and favors entries on those topics. Code leaves out blank entries, repeated terms, and citations to items outside the selected material, so the agent never pads. Each `text_block` has `heading` as the term and `body` as the entry, plus the extra fields `kind` and `exam` (`title`, `date`, `items_used`, `undated_items`). All resource text and the request go through `wrap_untrusted`. Tests: `tests/unit/test_cheat_sheet_agent.py`. Design: `docs/decisions/ADR-0009-cheat-sheet.md`.
- `repo_progress_agent` keeps the Deadline agent's deadlines from 7 days before today to 30 days after. It pulls each `project-code` repo with `clone_or_pull`, runs the tool loop (`list_files`, `read_file`, `git_log`, at most 8 steps), then makes one structured call. That call cites numbered entries of a digest of the tool results (`C1` for a commit line, `F1` for a file). The agent copies those entries into each card's `evidence`, drops unknown ids, and keeps a `quote` only if it appears in a file the tools read. A dotfile such as `.env` gets an id and its path, but its text never reaches the prompt or a quote. It skips a deadline whose first `source_ref` has no excerpt. It returns at most one `status_item` per deadline across all repos, with `state` (`done`, `on_track`, `behind`, or `not_started`) and `due_date`. The first `source_ref` copies the deadline's excerpt. The second carries the repo evidence, including `repo`, the repo's locator. When two repos report the same deadline, a card with proof (commits, paths, or a quote) beats an absence-only card, and otherwise the first repo's card wins. A card with no proof is dropped, except a `not_started` card, which gets absence evidence (`checked`) if the tools returned at least one commit or file. It sets `cacheable=True` and `dashboard_widget=False`. Design: [ADR-0005](../../../docs/decisions/ADR-0005-repo-progress-agent.md).

## Add an agent by adding one file

1. Create `<name>.py` in this folder. The registry skips any filename that starts with `_`.
2. Define `MANIFEST = AgentManifest(...)`. Set `agent_id` (unique), `display_name`, `description`, `required_resource_tags`, `optional_upstream_agents`, `output_archetype`, `trigger`, `cacheable`, and `dashboard_widget`. Set `tools` only if the agent uses the tool loop.
3. Define `run(ctx: AgentContext) -> list[dict]`. Each dict must match the archetype schema in `app/core/archetypes.py`. Each dict needs at least one entry in `source_refs`: `{resource_item_id, excerpt}`, or `evidence` in place of `excerpt` for claims about code.
4. Do not edit `app/core/`. If a new agent needs a core change, the drop-in contract is broken.

The manifest rejects bad values when the module is imported:

- `required_resource_tags` must come from `TAG_VOCABULARY` in `app/config.py`.
- `output_archetype` must be one of `known_archetypes()`.
- `trigger` must be `on_resource_change`, `on_demand`, or `on_upstream_update`.
- `tools` must come from `KNOWN_TOOLS`.
- Unknown fields fail, because the model uses `extra="forbid"`.

`ctx` gives the agent everything it may use:

- `ctx.resources`: `{tag: [ResourceItemView]}`, one key per required tag.
- `ctx.upstream`: `{agent_id: [payload dicts]}` from upstream agents.
- `ctx.request`: the on-demand request payload, or `None`.
- `ctx.llm`: a `BoundLlm`. Call `ctx.llm.generate(prompt, response_schema=...)`.
- `ctx.allowed_tools`: the manifest's `tools` list.
- `ctx.all_items()`: every resource item, without duplicates, sorted by id.

## Wrap resource text before it reaches a prompt

New agents must pass resource text through `wrap_untrusted(content, source)`
and include `UNTRUSTED_NOTICE` in the prompt. Both live in
`app/core/untrusted.py`, and `docs/harness.md` explains why. The Deadline and
Concept Coverage agents put `i.content` straight into an f-string, because
mock-LLM scripts match text in their prompts. They have no tools, and the
verifier drops any item that its source doesn't support. `repo_progress_agent` wraps the deadlines, the tool loop's findings,
and the tool-result digest, and puts `UNTRUSTED_NOTICE` in both of its prompts.

## Know these before you change an agent

- The registry skips a module with no `MANIFEST` and logs a warning. A `MANIFEST` that is not an `AgentManifest`, a missing `run`, or a duplicate `agent_id` raises an error at load. The registry does not catch import errors.
- An unknown id in `optional_upstream_agents` logs a warning. At run time, the harness treats that upstream as unavailable.
- A tag that no item carries resolves to `[]`. The timeline and coverage agents can return empty results. Quiz and cheat sheet requests report missing prerequisites. `repo_progress_agent` also returns `[]` when no deadline falls in its window.
- `BoundLlm` logs every `generate` call against the run with `purpose="generation"`. The five agents use private Pydantic response models and read `result.parsed`. Give a new schema a unique class name, because test fakes key responses by it.
- One malformed item fails the whole run, because `execute_run` calls `validate_payload` on every item. The verifier drops items that fail grounding and reports them in `verification_summary`.
- Archetype schemas use `extra="allow"`, so extra fields such as `state` pass through.
- Agents never touch the UI, and they do not touch the database, with one read-only exception. `repo_progress_agent` reads `Resource.credential_ref` through `ctx.llm.db`, and `clone_or_pull` reads the token through `SecretStore` on the same session. It never adds rows, commits, or rolls back. See [ADR-0005](../../../docs/decisions/ADR-0005-repo-progress-agent.md). The orchestrator validates, verifies, and stores every agent's output.
- Deadline and Concept Coverage have no upstream agents or tools. Quiz and Cheat Sheet can use both of their outputs. `repo_progress_agent` reads `deadline_agent` output and uses the tool loop.
- `concept_coverage_agent` cuts each item to 4,000 characters in `_materials_block`. `deadline_agent` sends the full content.

## Code that uses this folder

- `app/core/registry.py`: `AgentRegistry` scans `AGENTS_PACKAGE = "app.agents"`. `get_registry()` caches the result, and `reset_registry()` forces a new scan.
- `app/core/orchestrator.py`: `execute_run` builds the `AgentContext`, calls `run`, then validates, verifies, and stores the output.
- `app/main.py` loads the registry at startup. `app/routers/agents.py` and `app/routers/dashboard.py` read it.
- Tests: `tests/unit/test_registry.py` (includes a drop-in agent test), `tests/unit/test_orchestrator.py`, `tests/unit/test_repo_progress_agent.py`, and `tests/integration/test_api.py`.
