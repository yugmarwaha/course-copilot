# Custom Agent: Exam Cheat Sheet

## What it does and for whom

For a student preparing for an exam. You type which exam
("cheat sheet for midterm 1"). The agent finds that exam's date, gathers the
slides, readings and your notes from before it, and pulls out the key
definitions, formulas and facts. Each entry quotes the material it came from.
On the Cheat Sheet page you pin the entries you want, reorder them, and watch a
meter that shows when the sheet is full (one page).

## Manifest

```python
MANIFEST = AgentManifest(
    agent_id="cheat_sheet_agent",
    display_name="Exam Cheat Sheet",
    description=(
        "Builds a one-page exam cheat sheet of key definitions, formulas and "
        "facts from course material before a chosen exam."
    ),
    required_resource_tags=["slides", "reading", "personal-notes"],
    optional_upstream_agents=["deadline_agent", "concept_coverage_agent"],
    output_archetype="text_block",  # heading = term, body = definition
    trigger="on_demand",
    cacheable=True,
    dashboard_widget=False,
)
```

## Why the output is groundable

Every entry is a definition, formula or fact copied or closely restated from a
slide, reading or note, and its `source_ref` carries that exact excerpt. The
verifier only has to check "does this excerpt say this?". Nothing is invented.
The exam date comes from the Deadline agent's output, which is itself verified
and cited.

## UI surface

A dedicated Cheat Sheet page: a free-text box to pick the exam, a list of
candidate entries, pin/unpin, drag to reorder, a one-page size meter, and a
link from each entry to its source excerpt.

## Considered and rejected

- **Study planner** ("study X on Monday"): not groundable, since a plan is
  advice, not something a source says.
- **A new archetype**: `text_block` already fits (heading + body), and the
  shipped archetypes are lower risk.
- **Including every topic automatically**: too long to be useful; the student
  chooses what makes the cut.
- **Practice questions**: that is the Quiz agent's job.
