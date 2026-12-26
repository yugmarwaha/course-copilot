"""Course-local planning, recall practice, and cited conversations."""

from datetime import date, timedelta
from typing import Literal

from app.core.read_cache import snapshot
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, func, case
from sqlalchemy.orm import Session

from app.core.llm import LlmClient
from app.core.orchestrator import latest_output_run
from app.core.retrieval import ask
from app.database import get_db
from app.models import ChatTurn, Flashcard, StudyTask, Resource, QuizAttemptQuestion

router = APIRouter(prefix="/api", tags=["study"])


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class Question(Input):
    question: str = Field(min_length=1, max_length=2000)


class CardInput(Input):
    front: str = Field(min_length=1, max_length=2000)
    back: str = Field(min_length=1, max_length=6000)
    today: date


class Grade(Input):
    rating: Literal["again", "good", "easy"]
    today: date


class TaskInput(Input):
    title: str = Field(min_length=1, max_length=255)
    day: date
    minutes: int = Field(default=25, ge=1, le=480)


class Completion(Input):
    done: bool


class Plan(Input):
    today: date
    minutes: int = Field(default=25, ge=5, le=180)


def record(db, model, row_id):
    row = db.get(model, row_id)
    if row is None:
        raise HTTPException(404, "Item not found in this course")
    return row


def deadlines(db):
    run = latest_output_run(db, "deadline_agent")
    events = []
    for item in run.items if run else []:
        if item.verification_status == "verified":
            try:
                day = date.fromisoformat(item.payload["date"])
            except (ValueError, KeyError, TypeError):
                continue
            events.append({"day": day, "title": item.payload["title"], "id": item.id})
    return sorted(events, key=lambda x: x["day"])


def progress(db):
    q = QuizAttemptQuestion
    rows = db.execute(
        select(
            q.topic,
            func.count(q.id),
            func.sum(case((q.is_correct.is_(True), 1), else_=0)),
        )
        .where(q.is_correct.is_not(None))
        .group_by(q.topic)
        .order_by(func.min(q.id))
    )
    totals = {}
    for topic, total, correct in rows:
        name = topic or "General review"
        entry = totals.setdefault(name, dict(topic=name, total=0, correct=0))
        entry["total"] += total
        entry["correct"] += int(correct)
    return sorted(totals.values(), key=lambda row: row["correct"] / row["total"])


def tasks(db):
    return list(
        db.scalars(
            select(StudyTask).order_by(
                StudyTask.done, StudyTask.day.is_(None), StudyTask.day, StudyTask.id
            )
        )
    )


@router.get("/study")
def read_study(db: Session = Depends(get_db), compact: bool = False):
    return snapshot(
        db, "study/compact" if compact else "study", dict, lambda: overview(db, compact)
    )


def overview(db: Session, compact: bool = False):
    # Read scalar columns directly so we never build ORM objects just to encode them.
    t = StudyTask
    task_rows = db.execute(
        select(
            t.id,
            t.title,
            t.day,
            t.minutes,
            t.done,
            t.origin,
            t.external_id,
            t.due_at,
            t.course_id,
        ).order_by(t.done, t.day.is_(None), t.day, t.id)
    ).mappings()
    data = {
        "tasks": [dict(row) for row in task_rows],
        "topics": progress(db),
        "deadlines": deadlines(db),
        "resources": db.scalar(select(func.count(Resource.id))),
    }
    c = Flashcard
    if compact:
        # Let the browser determine today in its own time zone.
        data["reviews_by_day"] = {
            day.isoformat(): count
            for day, count in db.execute(
                select(c.due, func.count(c.id)).group_by(c.due)
            )
        }
    else:
        data["cards"] = _deck(db)
    return data


@router.get("/cards")
def read_cards(db: Session = Depends(get_db)):
    return snapshot(db, "cards", list[dict], lambda: _deck(db))


def _deck(db):
    c = Flashcard
    return [
        dict(row)
        for row in db.execute(
            select(
                c.id,
                c.front,
                c.back,
                c.due,
                c.interval_days,
                c.reviews,
                c.course_id,
            ).order_by(c.due, c.id)
        ).mappings()
    ]


@router.post("/tasks", status_code=201)
def add_task(body: TaskInput, db: Session = Depends(get_db)):
    task = StudyTask(**body.model_dump())
    db.add(task)
    db.commit()
    return task


@router.patch("/tasks/{task_id}")
def complete_task(task_id: int, body: Completion, db: Session = Depends(get_db)):
    task = record(db, StudyTask, task_id)
    task.done = body.done
    db.commit()
    return task


@router.delete("/tasks/{task_id}", status_code=204)
def delete_task(task_id: int, db: Session = Depends(get_db)):
    db.delete(record(db, StudyTask, task_id))
    db.commit()


@router.post("/plan")
def plan(body: Plan, db: Session = Depends(get_db)):
    current = tasks(db)
    targets = deadlines(db) + [
        dict(day=t.day, title=t.title)
        for t in current
        if t.origin != "plan" and not t.done and t.day
    ]
    targets = sorted(
        [e for e in targets if e["day"] >= body.today], key=lambda e: e["day"]
    )
    topics = [t["topic"] for t in progress(db) if t["correct"] < t["total"]]
    due = db.scalar(select(func.count(Flashcard.id)).where(Flashcard.due <= body.today))
    if not targets and not topics and not due:
        raise HTTPException(
            422,
            "Add a dated task, take a quiz or create flashcards to personalize your plan.",
        )
    existing = {t.external_id for t in current}
    for n in range(7):
        day = body.today + timedelta(days=n)
        key = f"plan:{day}"
        if key in existing:
            continue
        upcoming = next((e for e in targets if e["day"] >= day), None)
        if n == 0 and due:
            title = f"Review {due} due flashcard{'s' if due != 1 else ''}"
        elif upcoming and (not topics or n % 2 == 0 or upcoming["day"] == day):
            title = "Prepare for " + upcoming["title"]
        elif topics:
            title = "Practice " + topics[(n // 2 if upcoming else n) % len(topics)]
        else:
            continue
        db.add(
            StudyTask(
                day=day,
                title=title[:255],
                minutes=body.minutes,
                origin="plan",
                external_id=key,
            )
        )
    db.commit()
    return tasks(db)


@router.post("/cards", status_code=201)
def add_card(body: CardInput, db: Session = Depends(get_db)):
    card = Flashcard(front=body.front, back=body.back, due=body.today)
    db.add(card)
    db.commit()
    return card


@router.post("/cards/{card_id}/review")
def review_card(card_id: int, body: Grade, db: Session = Depends(get_db)):
    card = record(db, Flashcard, card_id)
    if card.due > body.today:
        raise HTTPException(409, "Card already reviewed")
    days = {
        "again": 0,
        "good": max(1, card.interval_days * 2),
        "easy": max(4, card.interval_days * 3),
    }
    card.interval_days = min(days[body.rating], 365)
    card.due = body.today + timedelta(days=card.interval_days)
    card.reviews += 1
    db.commit()
    return card


@router.delete("/cards/{card_id}", status_code=204)
def delete_card(card_id: int, db: Session = Depends(get_db)):
    db.delete(record(db, Flashcard, card_id))
    db.commit()


@router.get("/chat")
def history(db: Session = Depends(get_db)):
    return list(
        reversed(
            db.scalars(select(ChatTurn).order_by(ChatTurn.id.desc()).limit(50)).all()
        )
    )


@router.post("/chat")
def chat(body: Question, db: Session = Depends(get_db)):
    try:
        return ask(db, LlmClient(), body.question)
    except ValueError:
        raise HTTPException(
            422, "Add readable course materials or try rephrasing your question."
        ) from None
    except RuntimeError:
        raise HTTPException(
            502, "Couldn't get a verified answer. Check the AI provider and try again."
        ) from None


@router.delete("/chat", status_code=204)
def clear_chat(db: Session = Depends(get_db)):
    for turn in db.scalars(select(ChatTurn)):
        db.delete(turn)
    db.commit()
