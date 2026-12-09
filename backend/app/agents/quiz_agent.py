"""Quiz agent (T6): one free-text request in, grounded questions out.

The agent does its own request handling, in three model calls:

1. parse the free text into {scope, count, format};
2. resolve the scope to resource items, using the upstream timeline and
   topics plus each item's CURRENT lecture number and date (the student can
   edit them, so nothing is cached here);
3. write exactly `count` questions from those items, each citing the text
   it came from.

The harness then verifies every question. This agent never pads: a question
that fails verification is dropped and disclosed, so a quiz may come out
shorter than asked. Each question carries `quiz_scope` (the parsed request
and the items it resolved to) and `topic`, which the quiz router stores with
the attempt. Design: docs/decisions/ADR-0008-quiz-agent.md
"""

import logging

from pydantic import BaseModel

from app.core.manifest import AgentContext, AgentManifest, ResourceItemView
from app.core.untrusted import UNTRUSTED_NOTICE, wrap_untrusted

logger = logging.getLogger(__name__)

MANIFEST = AgentManifest(
    agent_id="quiz_agent",
    display_name="Quiz",
    description=(
        "Writes a quiz from a free-text request such as 'Quiz me on unit 1 "
        "with 20 multiple choice questions'. Every question cites the course "
        "material it was drawn from."
    ),
    required_resource_tags=["personal-notes", "slides", "reading"],
    optional_upstream_agents=["deadline_agent", "concept_coverage_agent"],
    output_archetype="qa_item",
    trigger="on_demand",
    cacheable=True,
    dashboard_widget=False,
)

DEFAULT_COUNT = 10
MAX_COUNT = 25
MAX_ITEM_CHARS = 3_000
MAX_MATERIAL_CHARS = 40_000
MAX_UPSTREAM_LINES = 60

MULTIPLE_CHOICE = "multiple_choice"
TRUE_FALSE = "true_false"


class QuizError(ValueError):
    """The request cannot become a quiz. The message is shown to the student."""


class _SourceRef(BaseModel):
    resource_item_id: int
    excerpt: str


class _ParsedRequest(BaseModel):
    all_material: bool
    scope: str
    count: int | None
    format: str


class _ScopeResolution(BaseModel):
    item_ids: list[int]


class _Question(BaseModel):
    question: str
    choices: list[str]
    correct_index: int
    topic: str
    source_refs: list[_SourceRef]


class _Questions(BaseModel):
    questions: list[_Question]


_PARSE_PROMPT = """{notice}

A student asked for a quiz. Read the request and extract:
- all_material: true if they want everything, false if they name a unit,
  lecture, topic, or date range
- scope: the part they named, as a short phrase such as "unit 1" or
  "lectures 3 to 5"; empty when all_material is true
- count: how many questions they asked for, or null if they gave no number
- format: "multiple_choice" or "true_false"; use "multiple_choice" for
  anything else or when they gave none

{request}
"""

_RESOLVE_PROMPT = """{notice}

Pick the course materials that belong to this quiz scope: {scope!r}.

Use the lecture numbers and dates of the materials, and the course timeline
and topics below, to decide where the scope starts and ends. Return only item
ids from the list. Return an empty list if nothing matches.

COURSE TIMELINE AND TOPICS:
{upstream}

MATERIALS (id, tags, title, lecture number, date):
{candidates}
"""

_QUESTIONS_PROMPT = """{notice}

Write exactly {count} {format_name} questions for a student, using only the
materials below. Quiz scope: {scope}.

For each question:
- question: the question text
- choices: {choices_rule}
- correct_index: the position of the correct choice, starting at 0
- topic: a short topic name, 1 to 4 words
- source_refs: at least one entry with the resource item id and a SHORT
  VERBATIM excerpt (150 characters or fewer) that directly supports the
  correct answer

Do not ask about anything the materials do not say.

MATERIALS:
{materials}
"""


def _clamp_count(count: int | None) -> int:
    if count is None or count < 1:
        return DEFAULT_COUNT
    return min(count, MAX_COUNT)


def _normalize_format(raw: str) -> str:
    cleaned = raw.lower().replace("-", "_").replace("/", "_").replace(" ", "_")
    return TRUE_FALSE if "true" in cleaned and "false" in cleaned else MULTIPLE_CHOICE


def _request_text(ctx: AgentContext) -> str:
    text = ((ctx.request or {}).get("text") or "").strip()
    if not text:
        raise QuizError(
            "Say what to quiz on, for example: Quiz me on unit 1 with 10 "
            "multiple choice questions."
        )
    return text


def _upstream_summary(upstream: dict[str, list[dict]]) -> str:
    lines: list[str] = []
    for payload in upstream.get("deadline_agent", []):
        lines.append(f"{payload.get('date', '')}: {payload.get('title', '')}")
    for payload in upstream.get("concept_coverage_agent", []):
        lines.append(f"topic {payload.get('label', '')}: {payload.get('detail', '')}")
    return "\n".join(lines[:MAX_UPSTREAM_LINES]) or "(none)"


def _candidate_line(item: ResourceItemView) -> str:
    meta = item.meta or {}
    return (
        f"- id {item.id} [{', '.join(item.tags)}] {item.title!r} "
        f"lecture_number={meta.get('lecture_number')} date={meta.get('date')}"
    )


def _resolve_items(
    ctx: AgentContext, parsed: _ParsedRequest, candidates: list[ResourceItemView]
) -> list[ResourceItemView]:
    if parsed.all_material:
        return candidates
    prompt = _RESOLVE_PROMPT.format(
        notice=UNTRUSTED_NOTICE,
        scope=wrap_untrusted(parsed.scope, "requested scope"),
        upstream=wrap_untrusted(_upstream_summary(ctx.upstream), "course timeline"),
        candidates=wrap_untrusted(
            "\n".join(_candidate_line(i) for i in candidates), "material list"
        ),
    )
    result = ctx.llm.generate(prompt, response_schema=_ScopeResolution)
    # The model may name an id that is not a candidate; only real ones count.
    chosen = set(result.parsed.item_ids)
    selected = [i for i in candidates if i.id in chosen]
    if not selected:
        raise QuizError(f"No course material matched {parsed.scope!r}.")
    return selected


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


def _well_formed(q: _Question) -> bool:
    return (
        bool(q.question.strip())
        and len(q.choices) >= 2
        and 0 <= q.correct_index < len(q.choices)
        and any(r.excerpt.strip() for r in q.source_refs)
    )


def run(ctx: AgentContext) -> list[dict]:
    text = _request_text(ctx)
    candidates = sorted(ctx.all_items(), key=lambda i: i.id)
    if not candidates:
        raise QuizError(
            "There are no notes, slides, or readings to quiz on. Add some "
            "resources first."
        )

    parsed = ctx.llm.generate(
        _PARSE_PROMPT.format(
            notice=UNTRUSTED_NOTICE, request=wrap_untrusted(text, "quiz request")
        ),
        response_schema=_ParsedRequest,
    ).parsed
    count = _clamp_count(parsed.count)
    count_note = None
    if parsed.count is not None and parsed.count > MAX_COUNT:
        count_note = (
            f"You asked for {parsed.count} questions. A quiz has at most "
            f"{MAX_COUNT}, so this one asked for {count}."
        )
    fmt = _normalize_format(parsed.format)

    selected = _resolve_items(ctx, parsed, candidates)
    scope_label = "all material" if parsed.all_material else parsed.scope

    result = ctx.llm.generate(
        _QUESTIONS_PROMPT.format(
            notice=UNTRUSTED_NOTICE,
            count=count,
            format_name="true/false" if fmt == TRUE_FALSE else "multiple choice",
            scope=wrap_untrusted(scope_label, "requested scope"),
            choices_rule=(
                'exactly ["True", "False"]'
                if fmt == TRUE_FALSE
                else "exactly 4 choices, one correct"
            ),
            materials=_materials_block(selected),
        ),
        response_schema=_Questions,
    )

    drafts = [q for q in result.parsed.questions if _well_formed(q)][:count]
    skipped = len(result.parsed.questions) - len(drafts)
    if skipped > 0:
        logger.info("Quiz agent left out %d malformed or surplus questions", skipped)
    if not drafts:
        raise QuizError(f"No questions could be written for {scope_label!r}.")

    quiz_scope = {
        "text": text,
        "scope": scope_label,
        "all_material": parsed.all_material,
        "count": count,
        "count_note": count_note,
        "format": fmt,
        "resource_item_ids": [i.id for i in selected],
    }
    return [
        {
            "question": q.question.strip(),
            "choices": q.choices,
            "correct_index": q.correct_index,
            "topic": q.topic.strip() or scope_label,
            "source_refs": [r.model_dump() for r in q.source_refs if r.excerpt.strip()],
            "quiz_scope": quiz_scope,
        }
        for q in drafts
    ]
