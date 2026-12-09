"""Exam Cheat Sheet agent (T8): key terms from the material before a chosen exam.

The student types which exam ("cheat sheet for midterm 1"). The agent:

1. picks the exam from the Deadline agent's verified timeline, by entry
   number, so the model cannot invent an exam or a date;
2. keeps the slides, readings and notes dated on or before that exam. Items
   with no date are kept, because the agent cannot tell when they apply;
3. pulls out up to 30 definitions, formulas and facts, each quoting the text
   it came from.

The harness then verifies every entry. This agent never pads: an entry that
fails verification is dropped and disclosed. Each entry carries `kind` and
`exam` (title, date, and how many undated items were used) for the page.
Design: docs/decisions/ADR-0009-cheat-sheet.md
"""

import logging
from datetime import date

from pydantic import BaseModel

from app.core.manifest import AgentContext, AgentManifest, ResourceItemView
from app.core.untrusted import UNTRUSTED_NOTICE, wrap_untrusted

logger = logging.getLogger(__name__)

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

MAX_ENTRIES = 30
MAX_ITEM_CHARS = 3_000
MAX_MATERIAL_CHARS = 40_000
MAX_TIMELINE_LINES = 80
KINDS = ("definition", "formula", "fact")


class CheatSheetError(ValueError):
    """The request cannot become a cheat sheet. The message is shown to the student."""


class _SourceRef(BaseModel):
    resource_item_id: int
    excerpt: str


class _ExamChoice(BaseModel):
    entry_number: int | None  # 1-based number from the timeline, or null


class _Entry(BaseModel):
    term: str
    text: str
    kind: str
    source_ref: _SourceRef


class _Entries(BaseModel):
    entries: list[_Entry]


_PICK_PROMPT = """{notice}

A student wants an exam cheat sheet. Below are the dated events on the
course timeline, numbered. Return the number of the entry for the exam they
ask about, or null if none of them is that exam.

STUDENT REQUEST:
{request}

COURSE TIMELINE:
{timeline}
"""

_ENTRIES_PROMPT = """{notice}

Write the content of a one-page cheat sheet for this exam: {exam}.

Pick at most {limit} of the most important definitions, formulas and facts a
student should have on the sheet. Use only the materials below. For each:
- term: the term, formula name, or a 2 to 5 word label for the fact
- text: the definition, formula or fact, copied or closely restated and kept
  short enough for a cheat sheet
- kind: "definition", "formula" or "fact"
- source_ref: the resource item id and a SHORT VERBATIM excerpt (150
  characters or fewer) that states it

Do not include anything the materials do not say.

{topics}MATERIALS:
{materials}
"""


def _topics_block(ctx: AgentContext) -> str:
    """The Concept Coverage topics, wrapped, or nothing if there are none."""
    labels = [
        str(p.get("label", "")).strip()
        for p in ctx.upstream.get("concept_coverage_agent", [])
    ]
    listing = "\n".join(f"- {label}" for label in labels if label)
    if not listing:
        return ""
    return (
        "Favor entries on these topics when the materials cover them:\n"
        + wrap_untrusted(listing, "course topics")
        + "\n\n"
    )


def _request_text(ctx: AgentContext) -> str:
    text = ((ctx.request or {}).get("text") or "").strip()
    if not text:
        raise CheatSheetError(
            "Say which exam the cheat sheet is for, for example: cheat sheet "
            "for midterm 1."
        )
    return text


def _parse_date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _timeline(ctx: AgentContext) -> list[dict]:
    """Dated events from the Deadline agent whose date can be read."""
    entries = [
        p for p in ctx.upstream.get("deadline_agent", []) if _parse_date(p.get("date"))
    ]
    return entries[:MAX_TIMELINE_LINES]


def _pick_exam(ctx: AgentContext, text: str) -> dict:
    timeline = _timeline(ctx)
    if not timeline:
        raise CheatSheetError(
            "No exam dates were found. Add the course schedule as a resource "
            "and let the Deadline agent read it."
        )
    listing = "\n".join(
        f"{n}. {p['date']}: {p.get('title', '')}" for n, p in enumerate(timeline, 1)
    )
    choice = ctx.llm.generate(
        _PICK_PROMPT.format(
            notice=UNTRUSTED_NOTICE,
            request=wrap_untrusted(text, "cheat sheet request"),
            timeline=wrap_untrusted(listing, "course timeline"),
        ),
        response_schema=_ExamChoice,
    ).parsed.entry_number
    # A number outside the list is not an exam.
    if choice is None or not 1 <= choice <= len(timeline):
        raise CheatSheetError(f"No exam on the course timeline matches {text!r}.")
    return timeline[choice - 1]


def _items_before(
    items: list[ResourceItemView], exam_date: date
) -> tuple[list[ResourceItemView], int]:
    """Items dated on or before the exam, plus undated ones, and how many were undated."""
    selected: list[ResourceItemView] = []
    undated = 0
    for item in sorted(items, key=lambda i: i.id):
        item_date = _parse_date((item.meta or {}).get("date"))
        if item_date is None:
            undated += 1
            selected.append(item)
        elif item_date <= exam_date:
            selected.append(item)
    return selected, undated


def _materials_block(items: list[ResourceItemView]) -> str:
    blocks: list[str] = []
    used = 0
    for item in items:
        body = (item.content or "")[:MAX_ITEM_CHARS]
        if blocks and used + len(body) > MAX_MATERIAL_CHARS:
            break
        used += len(body)
        blocks.append(
            f"resource item {item.id}:\n"
            + wrap_untrusted(body, f"resource item {item.id}: {item.title}")
        )
    return "\n\n".join(blocks)


def run(ctx: AgentContext) -> list[dict]:
    text = _request_text(ctx)
    exam_entry = _pick_exam(ctx, text)
    exam_date = _parse_date(exam_entry["date"])
    assert exam_date is not None  # _timeline keeps only readable dates
    exam_label = f"{exam_entry.get('title', 'exam')} ({exam_entry['date']})"

    selected, undated = _items_before(ctx.all_items(), exam_date)
    if not selected:
        raise CheatSheetError(
            f"No slides, readings or notes are dated on or before {exam_entry['date']}."
        )
    allowed_ids = {i.id for i in selected}

    result = ctx.llm.generate(
        _ENTRIES_PROMPT.format(
            notice=UNTRUSTED_NOTICE,
            exam=wrap_untrusted(exam_label, "exam from the course timeline"),
            limit=MAX_ENTRIES,
            topics=_topics_block(ctx),
            materials=_materials_block(selected),
        ),
        response_schema=_Entries,
    )

    exam = {
        "title": exam_entry.get("title", ""),
        "date": exam_entry["date"],
        "items_used": len(selected),
        "undated_items": undated,
    }
    output: list[dict] = []
    seen_terms: set[str] = set()
    for entry in result.parsed.entries:
        term, body = entry.term.strip(), entry.text.strip()
        excerpt = entry.source_ref.excerpt.strip()
        if not (term and body and excerpt):
            continue
        # A citation outside the selected material would only be dropped by the
        # verifier after a model call, so refuse it here.
        if entry.source_ref.resource_item_id not in allowed_ids:
            continue
        if term.lower() in seen_terms:
            continue
        seen_terms.add(term.lower())
        kind = entry.kind.strip().lower()
        output.append(
            {
                "heading": term,
                "body": body,
                "kind": kind if kind in KINDS else "fact",
                "exam": exam,
                "source_refs": [
                    {
                        "resource_item_id": entry.source_ref.resource_item_id,
                        "excerpt": excerpt,
                    }
                ],
            }
        )
        if len(output) == MAX_ENTRIES:
            break

    if not output:
        raise CheatSheetError(f"No key terms could be pulled for {exam_label}.")
    return output
