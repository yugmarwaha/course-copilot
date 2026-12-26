"""Quiz attempts: start one from a quiz run, submit answers, review the result.

The server scores. A question's `correct_index` and its sources leave the
server only after the attempt is submitted, so the page never holds the
answers while the student is still answering. Each attempt is stored in
`quiz_attempts` and `quiz_attempt_questions`, with the topic each question
came from. Design: docs/decisions/ADR-0008-quiz-agent.md
"""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.core.read_cache import snapshot
from app.database import get_db
from app.models import AgentRun, QuizAttempt, QuizAttemptQuestion, ResourceItem
from app.schemas.api import (
    QuizAttemptCreate,
    QuizAttemptOut,
    QuizAttemptSummary,
    QuizQuestionOut,
    QuizReviewOut,
    QuizReviewQuestionOut,
    QuizSourceOut,
    QuizSubmit,
)

router = APIRouter(prefix="/api", tags=["quiz"])

QUIZ_AGENT_ID = "quiz_agent"


def _get_attempt(db: Session, attempt_id: int) -> QuizAttempt:
    attempt = db.get(QuizAttempt, attempt_id)
    if attempt is None:
        raise HTTPException(404, f"no quiz attempt {attempt_id}")
    return attempt


def _questions(attempt: QuizAttempt) -> list[QuizAttemptQuestion]:
    return sorted(attempt.questions, key=lambda q: q.id)


def _header(attempt: QuizAttempt) -> dict:
    scope = attempt.resolved_scope or {}
    total = len(attempt.questions)
    requested = scope.get("count", total)
    return {
        "id": attempt.id,
        "raw_request": attempt.raw_request,
        "scope": scope.get("scope", ""),
        "requested_count": requested,
        "verified_count": total,
        "shortfall": max(0, requested - total),
        "dropped_notes": scope.get("dropped_notes", []),
        "count_note": scope.get("count_note"),
        "completed": attempt.completed_at is not None,
        "score": attempt.score,
        "total": total,
        "created_at": attempt.created_at,
        "completed_at": attempt.completed_at,
    }


def _question_out(position: int, row: QuizAttemptQuestion) -> dict:
    payload = row.question_payload
    return {
        "id": row.id,
        "position": position,
        "question": payload["question"],
        "choices": payload["choices"],
        "topic": row.topic,
    }


def _review(db: Session, attempt: QuizAttempt) -> QuizReviewOut:
    questions = []
    for position, row in enumerate(_questions(attempt)):
        payload = row.question_payload
        sources = []
        for ref in payload.get("source_refs", []):
            item = db.get(ResourceItem, ref["resource_item_id"])
            sources.append(
                QuizSourceOut(
                    resource_item_id=ref["resource_item_id"],
                    excerpt=ref.get("excerpt"),
                    title=item.title if item else None,
                )
            )
        questions.append(
            QuizReviewQuestionOut(
                **_question_out(position, row),
                correct_index=payload["correct_index"],
                student_answer_index=row.student_answer_index,
                is_correct=bool(row.is_correct),
                source_refs=sources,
            )
        )
    return QuizReviewOut(**_header(attempt), questions=questions)


@router.post("/quiz/attempts", status_code=201)
def start_attempt(
    body: QuizAttemptCreate, db: Session = Depends(get_db)
) -> QuizAttemptOut:
    """Copy a quiz run's verified questions into a new attempt."""
    run = db.get(AgentRun, body.run_id)
    if run is None:
        raise HTTPException(404, f"no run {body.run_id}")
    if run.agent_id != QUIZ_AGENT_ID:
        raise HTTPException(422, f"run {run.id} is not a {QUIZ_AGENT_ID} run")
    if run.status != "succeeded":
        reason = run.error or f"the run is {run.status}"
        raise HTTPException(409, f"The quiz is not ready: {reason}")

    # A cache hit holds no items of its own; its output lives on the reused run.
    source = run
    if run.from_cache and run.reused_run_id is not None:
        source = db.get(AgentRun, run.reused_run_id) or run
    verified = sorted(
        (i for i in source.items if i.verification_status == "verified"),
        key=lambda i: i.position,
    )
    summary = source.verification_summary or {}
    if not verified:
        dropped = summary.get("items_dropped", 0)
        raise HTTPException(
            409,
            f"No question passed verification ({dropped} dropped). "
            "Try rewording the request.",
        )

    quiz_scope = dict(verified[0].payload.get("quiz_scope") or {})
    quiz_scope["dropped_notes"] = summary.get("notes", [])
    request = run.request_payload or {}
    attempt = QuizAttempt(
        raw_request=request.get("text") or quiz_scope.get("text", ""),
        resolved_scope=quiz_scope,
        agent_run_id=source.id,
    )
    for item in verified:
        payload = {k: v for k, v in item.payload.items() if k != "quiz_scope"}
        attempt.questions.append(
            QuizAttemptQuestion(
                question_payload=payload, topic=item.payload.get("topic", "")
            )
        )
    db.add(attempt)
    db.commit()
    return QuizAttemptOut(
        **_header(attempt),
        questions=[
            QuizQuestionOut(**_question_out(p, q))
            for p, q in enumerate(_questions(attempt))
        ],
    )


@router.get("/quiz/attempts", response_model=list[QuizAttemptSummary])
def list_attempts(db: Session = Depends(get_db)):
    return snapshot(
        db, "quiz/attempts", list[QuizAttemptSummary], lambda: _list_attempts(db)
    )


def _list_attempts(db: Session):
    totals = (
        select(
            QuizAttemptQuestion.quiz_attempt_id.label("attempt"),
            func.count(QuizAttemptQuestion.id).label("total"),
        )
        .group_by(QuizAttemptQuestion.quiz_attempt_id)
        .subquery()
    )
    attempts = db.execute(
        select(
            QuizAttempt.id,
            QuizAttempt.raw_request,
            QuizAttempt.resolved_scope,
            QuizAttempt.score,
            QuizAttempt.created_at,
            QuizAttempt.completed_at,
            totals.c.total,
        )
        .outerjoin(totals, totals.c.attempt == QuizAttempt.id)
        .order_by(QuizAttempt.id.desc())
    )
    return [
        QuizAttemptSummary(
            id=a.id,
            raw_request=a.raw_request,
            scope=(a.resolved_scope or {}).get("scope", ""),
            score=a.score,
            total=a.total or 0,
            created_at=a.created_at,
            completed_at=a.completed_at,
        )
        for a in attempts
    ]


@router.get("/quiz/attempts/{attempt_id}")
def get_attempt(attempt_id: int, db: Session = Depends(get_db)) -> QuizAttemptOut:
    """The questions only. Answers and sources come from /review after submit."""
    attempt = _get_attempt(db, attempt_id)
    return QuizAttemptOut(
        **_header(attempt),
        questions=[
            QuizQuestionOut(**_question_out(p, q))
            for p, q in enumerate(_questions(attempt))
        ],
    )


@router.post("/quiz/attempts/{attempt_id}/submit")
def submit_attempt(
    attempt_id: int, body: QuizSubmit, db: Session = Depends(get_db)
) -> QuizReviewOut:
    """Score the answers and return the review. An attempt is submitted once."""
    attempt = _get_attempt(db, attempt_id)
    if attempt.completed_at is not None:
        raise HTTPException(409, "This attempt was already submitted.")

    rows = {q.id: q for q in attempt.questions}
    chosen: dict[int, int | None] = {}
    for answer in body.answers:
        row = rows.get(answer.question_id)
        if row is None:
            raise HTTPException(
                422, f"question {answer.question_id} is not in this attempt"
            )
        if answer.question_id in chosen:
            raise HTTPException(422, f"question {answer.question_id} answered twice")
        choices = row.question_payload["choices"]
        if answer.answer_index is not None and not (
            0 <= answer.answer_index < len(choices)
        ):
            raise HTTPException(
                422,
                f"answer {answer.answer_index} is not a choice of question {row.id}",
            )
        chosen[answer.question_id] = answer.answer_index

    score = 0
    for row in rows.values():
        index = chosen.get(row.id)
        row.student_answer_index = index
        row.is_correct = index is not None and (
            index == row.question_payload["correct_index"]
        )
        score += int(row.is_correct)
    attempt.score = score
    attempt.completed_at = datetime.utcnow()
    db.commit()
    return _review(db, attempt)


@router.get("/quiz/attempts/{attempt_id}/review")
def review_attempt(attempt_id: int, db: Session = Depends(get_db)) -> QuizReviewOut:
    attempt = _get_attempt(db, attempt_id)
    if attempt.completed_at is None:
        raise HTTPException(409, "Submit the attempt before reviewing it.")
    return _review(db, attempt)
