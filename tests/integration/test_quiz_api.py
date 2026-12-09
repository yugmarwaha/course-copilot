"""T6 quiz attempts: start, answer, score, review, persist. No real LLM calls."""

import pytest
from fastapi.testclient import TestClient

from app.core import orchestrator
from app.database import get_db
from app.main import app
from app.models import AgentRun, QuizAttempt
from tests.conftest import FakeLlm, make_resource

REQUEST = "Quiz me on unit 1 with 2 questions"
EXCERPT = "Python lists store ordered items."
JUDGE_OK = {"supported": True, "reason": "stated"}


@pytest.fixture
def client(db, enqueued, registry):
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def notes(db):
    return make_resource(
        db,
        locator="https://example.edu/notes",
        items=[
            {
                "title": "Lecture 1 notes",
                "content": EXCERPT,
                "tags": ["personal-notes"],
                "meta": {"lecture_number": 1},
            }
        ],
    )


def _question(item_id, text, correct_index=0):
    return {
        "question": text,
        "choices": ["Ordered items", "Keys", "Unique values", "Nothing"],
        "correct_index": correct_index,
        "topic": "lists",
        "source_refs": [{"resource_item_id": item_id, "excerpt": EXCERPT}],
    }


def _llm(item_id, judge=JUDGE_OK):
    return FakeLlm(
        {
            "_ParsedRequest": {
                "all_material": False,
                "scope": "unit 1",
                "count": 2,
                "format": "multiple choice",
            },
            "_ScopeResolution": {"item_ids": [item_id]},
            "_Questions": {
                "questions": [_question(item_id, "Q1"), _question(item_id, "Q2")]
            },
            "_JudgeResponse": judge,
        }
    )


def make_quiz_run(client, db, llm, text=REQUEST):
    """Request a quiz through the API and run it, as the worker would."""
    response = client.post(
        "/api/agents/quiz_agent/runs", json={"payload": {"text": text}}
    )
    assert response.status_code == 202
    run_id = response.json()["id"]
    if response.json()["status"] == "queued":
        orchestrator.execute_run(db, llm, run_id)
    return run_id


def start(client, run_id):
    return client.post("/api/quiz/attempts", json={"run_id": run_id})


@pytest.fixture
def attempt(client, db, notes):
    llm = _llm(notes.items[0].id)
    response = start(client, make_quiz_run(client, db, llm))
    assert response.status_code == 201
    return response.json()


# ── starting an attempt ──────────────────────────────────────────────────────


def test_attempt_stores_the_verified_questions_with_topic_and_scope(
    client, db, attempt
):
    assert attempt["raw_request"] == REQUEST
    assert attempt["scope"] == "unit 1"
    assert [q["question"] for q in attempt["questions"]] == ["Q1", "Q2"]
    assert (
        attempt["requested_count"],
        attempt["verified_count"],
        attempt["shortfall"],
    ) == (2, 2, 0)

    stored = db.get(QuizAttempt, attempt["id"])
    assert stored.raw_request == REQUEST
    assert stored.resolved_scope["scope"] == "unit 1"
    assert stored.resolved_scope["count"] == 2
    assert stored.agent_run_id is not None
    assert {q.topic for q in stored.questions} == {"lists"}
    assert "quiz_scope" not in stored.questions[0].question_payload


def test_answers_and_sources_are_not_sent_before_submit(client, attempt):
    for body in (attempt, client.get(f"/api/quiz/attempts/{attempt['id']}").json()):
        text = str(body)
        assert "correct_index" not in text
        assert "source_refs" not in text
        assert EXCERPT not in text


def test_shortfall_is_reported_not_padded(client, db, notes):
    judge = [JUDGE_OK, {"supported": False, "reason": "not in the notes"}]
    run_id = make_quiz_run(client, db, _llm(notes.items[0].id, judge=judge))
    body = start(client, run_id).json()

    assert body["requested_count"] == 2
    assert body["verified_count"] == 1
    assert body["shortfall"] == 1
    assert body["dropped_notes"] == ["not in the notes"]
    assert len(body["questions"]) == 1


def test_cached_quiz_run_starts_an_attempt_from_the_reused_output(client, db, notes):
    llm = _llm(notes.items[0].id)
    first = make_quiz_run(client, db, llm)
    again = make_quiz_run(client, db, llm)  # same request: served from cache
    assert db.get(AgentRun, again).from_cache is True

    body = start(client, again).json()
    assert [q["question"] for q in body["questions"]] == ["Q1", "Q2"]
    assert db.get(QuizAttempt, body["id"]).agent_run_id == first


# ── refusing a run that is not a quiz ────────────────────────────────────────


def test_unknown_run_is_404(client):
    assert start(client, 9999).status_code == 404


def test_a_run_of_another_agent_is_rejected(client, db, registry):
    other = orchestrator.request_run(db, "deadline_agent", trigger="on_demand")
    assert start(client, other.id).status_code == 422


def test_a_queued_run_is_not_ready(client, notes):
    response = client.post(
        "/api/agents/quiz_agent/runs", json={"payload": {"text": REQUEST}}
    )
    started = start(client, response.json()["id"])
    assert started.status_code == 409
    assert "not ready" in started.json()["detail"]


def test_a_failed_run_says_why(client, db, notes):
    llm = FakeLlm(
        {
            "_ParsedRequest": {
                "all_material": False,
                "scope": "unit 7",
                "count": 2,
                "format": "x",
            },
            "_ScopeResolution": {"item_ids": []},
        }
    )
    started = start(client, make_quiz_run(client, db, llm))
    assert started.status_code == 409
    assert "No course material matched 'unit 7'" in started.json()["detail"]


def test_a_run_with_no_verified_question_is_refused(client, db, notes):
    judge = {"supported": False, "reason": "unsupported"}
    run_id = make_quiz_run(client, db, _llm(notes.items[0].id, judge=judge))
    started = start(client, run_id)
    assert started.status_code == 409
    assert "No question passed verification (2 dropped)" in started.json()["detail"]
    assert client.get("/api/quiz/attempts").json() == []


# ── scoring and review ───────────────────────────────────────────────────────


def _answers(attempt, *indexes):
    return {
        "answers": [
            {"question_id": q["id"], "answer_index": i}
            for q, i in zip(attempt["questions"], indexes, strict=True)
        ]
    }


def test_submit_scores_on_the_server_and_returns_the_review(client, db, attempt):
    response = client.post(
        f"/api/quiz/attempts/{attempt['id']}/submit", json=_answers(attempt, 0, 2)
    )
    assert response.status_code == 200
    review = response.json()

    assert (review["score"], review["total"], review["completed"]) == (1, 2, True)
    first, second = review["questions"]
    assert (
        first["is_correct"],
        first["student_answer_index"],
        first["correct_index"],
    ) == (True, 0, 0)
    assert (
        second["is_correct"],
        second["student_answer_index"],
        second["correct_index"],
    ) == (False, 2, 0)
    assert second["source_refs"] == [
        {
            "resource_item_id": second["source_refs"][0]["resource_item_id"],
            "excerpt": EXCERPT,
            "title": "Lecture 1 notes",
        }
    ]


def test_every_answer_is_persisted_per_question(client, db, attempt):
    client.post(
        f"/api/quiz/attempts/{attempt['id']}/submit", json=_answers(attempt, 0, 2)
    )

    stored = db.get(QuizAttempt, attempt["id"])
    db.refresh(stored)
    assert stored.score == 1
    assert stored.completed_at is not None
    rows = sorted(stored.questions, key=lambda q: q.id)
    assert [(r.student_answer_index, r.is_correct, r.topic) for r in rows] == [
        (0, True, "lists"),
        (2, False, "lists"),
    ]


def test_unanswered_questions_count_as_wrong(client, attempt):
    only_first = {
        "answers": [{"question_id": attempt["questions"][0]["id"], "answer_index": 0}]
    }
    review = client.post(
        f"/api/quiz/attempts/{attempt['id']}/submit", json=only_first
    ).json()

    assert review["score"] == 1
    assert review["questions"][1]["student_answer_index"] is None
    assert review["questions"][1]["is_correct"] is False


def test_submit_is_refused_twice(client, attempt):
    url = f"/api/quiz/attempts/{attempt['id']}/submit"
    assert client.post(url, json=_answers(attempt, 0, 0)).status_code == 200
    again = client.post(url, json=_answers(attempt, 1, 1))
    assert again.status_code == 409
    assert client.get(f"/api/quiz/attempts/{attempt['id']}/review").json()["score"] == 2


def test_review_needs_a_submitted_attempt(client, attempt):
    assert client.get(f"/api/quiz/attempts/{attempt['id']}/review").status_code == 409


def test_review_matches_the_submit_response(client, attempt):
    submitted = client.post(
        f"/api/quiz/attempts/{attempt['id']}/submit", json=_answers(attempt, 0, 1)
    ).json()
    assert client.get(f"/api/quiz/attempts/{attempt['id']}/review").json() == submitted


def test_questions_endpoint_still_hides_answers_after_submit(client, attempt):
    client.post(
        f"/api/quiz/attempts/{attempt['id']}/submit", json=_answers(attempt, 0, 0)
    )
    body = client.get(f"/api/quiz/attempts/{attempt['id']}").json()
    assert body["completed"] is True
    assert "correct_index" not in str(body)


@pytest.mark.parametrize(
    "bad_answers",
    [
        [{"question_id": 99999, "answer_index": 0}],
        [{"question_id": "Q", "answer_index": 0}],
    ],
)
def test_answers_for_unknown_questions_are_rejected(client, db, attempt, bad_answers):
    response = client.post(
        f"/api/quiz/attempts/{attempt['id']}/submit", json={"answers": bad_answers}
    )
    assert response.status_code == 422
    assert db.get(QuizAttempt, attempt["id"]).completed_at is None


def test_duplicate_and_out_of_range_answers_save_nothing(client, db, attempt):
    qid = attempt["questions"][0]["id"]
    url = f"/api/quiz/attempts/{attempt['id']}/submit"
    twice = [
        {"question_id": qid, "answer_index": 0},
        {"question_id": qid, "answer_index": 1},
    ]
    assert client.post(url, json={"answers": twice}).status_code == 422
    for index in (4, -1):
        out = [{"question_id": qid, "answer_index": index}]
        assert client.post(url, json={"answers": out}).status_code == 422

    stored = db.get(QuizAttempt, attempt["id"])
    db.refresh(stored)
    assert stored.completed_at is None and stored.score is None
    assert all(q.student_answer_index is None for q in stored.questions)


def test_unknown_attempt_is_404(client):
    for path in ("", "/review"):
        assert client.get(f"/api/quiz/attempts/9999{path}").status_code == 404
    assert (
        client.post("/api/quiz/attempts/9999/submit", json={"answers": []}).status_code
        == 404
    )


# ── history ──────────────────────────────────────────────────────────────────


def test_attempts_are_listed_newest_first_with_their_score(client, db, notes):
    run_id = make_quiz_run(client, db, _llm(notes.items[0].id))
    first = start(client, run_id).json()
    second = start(client, run_id).json()  # a retake of the same quiz
    client.post(f"/api/quiz/attempts/{first['id']}/submit", json=_answers(first, 0, 0))

    listed = client.get("/api/quiz/attempts").json()
    assert [a["id"] for a in listed] == [second["id"], first["id"]]
    assert [(a["score"], a["total"]) for a in listed] == [(None, 2), (2, 2)]
    assert listed[0]["scope"] == "unit 1"


def test_a_capped_count_is_reported_in_the_attempt(client, db, notes):
    llm = _llm(notes.items[0].id)
    llm.responses["_ParsedRequest"] = {**llm.responses["_ParsedRequest"], "count": 40}
    run_id = make_quiz_run(client, db, llm, text="Quiz me on unit 1 with 40 questions")
    body = start(client, run_id).json()

    assert body["count_note"] == (
        "You asked for 40 questions. A quiz has at most 25, so this one asked for 25."
    )


def test_a_count_within_the_limit_has_no_note_in_the_attempt(client, db, notes):
    run_id = make_quiz_run(client, db, _llm(notes.items[0].id))

    assert start(client, run_id).json()["count_note"] is None
