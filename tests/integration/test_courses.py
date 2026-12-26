"""Exercise the real course dependency and worker session boundary on SQLite."""

import httpx
import pytest

from app import database, worker
from app.config import get_settings
from app.models import (
    AgentRun,
    OutputItem,
    Resource,
    ResourceItem,
    QuizAttempt,
    QuizAttemptQuestion,
)
from app.routers import study
from tests.conftest import FakeLlm

SECOND = {"X-Course-Id": "2"}
TODAY = "2027-01-02"


def test_course_selection_and_validation(web):
    assert len(web.get("/api/courses").json()) == 2
    assert web.put("/api/courses/2", json={"name": "Graphs"}).json()["name"] == "Graphs"
    assert web.post("/api/courses", json={"name": " "}).status_code == 422
    assert web.get("/api/study", headers={"X-Course-Id": "999"}).status_code == 404


def test_course_worker_and_resource_visibility(web, db, monkeypatch, tmp_path):
    path = tmp_path / "notes.md"
    path.write_text("Quadrilaterals have four sides.")
    response = web.post(
        "/api/resources", headers=SECOND, json={"kind": "file", "locator": str(path)}
    )
    rid = response.json()["id"]
    fake = FakeLlm(
        {"Classification": {"tags": ["personal-notes"], "reasoning": "notes"}}
    )
    monkeypatch.setattr(worker, "_llm", fake)
    worker.ingest_resource_job(rid)
    row = web.get("/api/resources", headers=SECOND).json()[0]
    assert row["ingest_status"] == "ready"
    item = row["items"][0]
    assert item["tags"] == ["personal-notes"]
    assert web.get("/api/resources").json() == []
    assert web.get(f"/api/resource-items/{item['id']}").status_code == 404
    assert web.delete(f"/api/resources/{rid}").status_code == 404
    assert web.post(f"/api/resources/{rid}/reingest").status_code == 404
    assert web.get("/api/costs/summary").json()["total_calls"] == 0
    assert web.get("/api/costs/summary", headers=SECOND).json()["total_calls"] == 1
    assert db.get(Resource, rid) is None


@pytest.mark.parametrize(
    "agent",
    [
        "deadline_agent",
        "concept_coverage_agent",
        "cheat_sheet_agent",
        "repo_progress_agent",
        "quiz_agent",
    ],
)
def test_cross_course_output_hidden(web, agent):
    with database.SessionLocal(info={"course_id": 2}) as session:
        run = AgentRun(
            agent_id=agent,
            status="succeeded",
            items=[
                OutputItem(
                    archetype="text_block",
                    payload={"heading": "PRIVATE", "source_refs": []},
                )
            ],
        )
        session.add(run)
        session.commit()
        run_id = run.id
    for endpoint in ("/api/dashboard", "/api/agents", f"/api/agents/{agent}/output"):
        assert "PRIVATE" not in web.get(endpoint).text
    assert "PRIVATE" in web.get(f"/api/agents/{agent}/output", headers=SECOND).text
    for suffix in ("", "/tool-calls"):
        assert web.get(f"/api/runs/{run_id}" + suffix).status_code == 404
    assert web.post("/api/quiz/attempts", json={"run_id": run_id}).status_code == 404


def test_worker_cache_partition(web, monkeypatch):
    monkeypatch.setattr(worker, "_llm", FakeLlm())
    url = "/api/agents/deadline_agent/runs"
    run = web.post(url, headers=SECOND, json={}).json()
    worker.run_agent_job(run["id"])
    assert (
        web.get("/api/runs/" + str(run["id"]), headers=SECOND).json()["status"]
        == "succeeded"
    )
    assert web.post(url, headers=SECOND, json={}).json()["from_cache"]
    assert not web.post(url, json={}).json()["from_cache"]


def test_quiz_weak_topics_and_plan(web, db):
    attempt = QuizAttempt(
        raw_request="Quiz",
        score=0,
        questions=[
            QuizAttemptQuestion(question_payload={}, topic="Angles", is_correct=False)
        ],
    )
    db.add(attempt)
    db.commit()
    assert web.get("/api/quiz/attempts", headers=SECOND).json() == []
    assert (
        web.get(f"/api/quiz/attempts/{attempt.id}", headers=SECOND).status_code == 404
    )
    assert web.get("/api/study", headers=SECOND).json()["topics"] == []
    assert web.get("/api/study").json()["topics"] == [
        dict(topic="Angles", correct=0, total=1)
    ]
    body = dict(today=TODAY, minutes=45)
    assert web.post("/api/plan", headers=SECOND, json=body).status_code == 422
    for _ in range(2):
        plan = web.post("/api/plan", json=body).json()
        assert len(plan) == 7 and all(
            "Angles" in t["title"] and t["minutes"] == 45 for t in plan
        )
    task = "/api/tasks/" + str(plan[0]["id"])
    assert web.patch(task, headers=SECOND, json={"done": True}).status_code == 404
    assert web.delete(task, headers=SECOND).status_code == 404
    assert web.patch(task, json={"done": True}).json()["done"]


def test_flashcard_intervals(web):
    card = web.post(
        "/api/cards", json={"today": TODAY, "front": "Q", "back": "A"}
    ).json()
    path = "/api/cards/" + str(card["id"])
    assert web.get("/api/study", headers=SECOND).json()["cards"] == []
    assert web.delete(path, headers=SECOND).status_code == 404

    def review(day, rating):
        return web.post(path + "/review", json=dict(today=day, rating=rating))

    assert review(TODAY, "again").json()["interval_days"] == 0
    assert review(TODAY, "good").json()["due"] == "2027-01-03"
    assert review(TODAY, "easy").status_code == 409
    assert review("2027-01-03", "easy").json()["interval_days"] == 4
    assert review("2027-01-07", "good").json()["interval_days"] == 8


@pytest.mark.parametrize(
    "valid,supported", [(True, True), (False, True), (True, False)]
)
def test_rag_citation_gate_and_history(web, db, monkeypatch, valid, supported):
    resource = Resource(
        kind="file",
        locator="notes",
        items=[
            ResourceItem(
                content_text=("text " * 1200) + "A square has four equal sides."
            )
        ],
    )
    db.add(resource)
    db.commit()
    fake = FakeLlm(
        {
            "Answer": {
                "answer": "Four",
                "quotes": [
                    {
                        "passage": 1,
                        "excerpt": "four equal sides" if valid else "five sides",
                    }
                ],
            },
            "_JudgeResponse": {"supported": supported, "reason": "test"},
        }
    )
    monkeypatch.setattr(study, "LlmClient", lambda: fake)
    monkeypatch.setattr(get_settings(), "llm_provider", "gemini")
    body = {"question": "How many equal sides are in a square?"}
    assert web.post("/api/chat", headers=SECOND, json=body).status_code == 422
    result = web.post("/api/chat", json=body).json()
    assert bool(result["sources"]) == (valid and supported)
    assert (result["answer"] == "Four") == (valid and supported)
    assert web.get("/api/chat", headers=SECOND).json() == []
    web.delete("/api/chat", headers=SECOND)
    assert len(web.get("/api/chat").json()) == 1
    assert web.delete("/api/chat").status_code == 204
    assert web.get("/api/chat").json() == []


def test_embedding_cache_and_semantic_match(db, monkeypatch):
    from app.core.retrieval import search

    monkeypatch.setattr(get_settings(), "llm_provider", "openai")
    monkeypatch.setattr(get_settings(), "llm_base_url", "")
    fake = FakeLlm()
    calls = []

    def embed(db, texts):
        calls.append(texts)
        return [[1, 0] if t == "car" or "automobile" in t else [0, 1] for t in texts]

    fake.embed = embed
    db.add(
        Resource(
            kind="file",
            locator="notes",
            items=[ResourceItem(content_text=t) for t in ["chair", "automobile"]],
        )
    )
    db.commit()
    for _ in range(2):
        assert search(db, fake, "car")[0][2] == "automobile"
    assert [len(batch) for batch in calls] == [2, 1, 1]


def test_canvas_import_refresh_and_calendar(web, monkeypatch):
    calls = []

    def get(client, url):
        calls.append(url)
        assert client.headers["Authorization"] == "Bearer mock"
        first = len(calls) % 2
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            headers={"link": '</api/v1/courses/4/assignments?page=2>; rel="next"'}
            if first
            else {},
            json=[
                dict(
                    id=first,
                    name="Report, π;" + ("é" * 60) if first else "Undated",
                    due_at="2027-01-03T01:00:00Z" if first else None,
                )
            ],
        )

    monkeypatch.setattr(httpx.Client, "get", get)
    body = dict(
        url="https://school.instructure.com/courses/4",
        token="mock",
        timezone="America/Chicago",
    )
    for _ in range(2):
        assert web.post("/api/canvas/import", headers=SECOND, json=body).json() == {
            "count": 2
        }
    rows = web.request("GET", "/api/study", headers=SECOND).json()["tasks"]
    assert len(rows) == 2 and rows[0]["day"] == TODAY
    ics = web.request("GET", "/api/calendar.ics", headers=SECOND).content
    assert b"DTSTART:20270103T010000Z" in ics and b"Report\\," in ics
    assert all(len(line) <= 75 for line in ics.split(b"\r\n"))
    assert b"Report" not in web.request("GET", "/api/calendar.ics").content


def test_canvas_refuses_external_pages(web, monkeypatch):
    def get(client, url):
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            headers={
                "link": '<https://other.instructure.com/api/v1/courses/4/assignments>; rel="next"'
            },
            json=[],
        )

    monkeypatch.setattr(httpx.Client, "get", get)
    for host, status in [("untrusted.example", 422), ("school.instructure.com", 502)]:
        r = web.post(
            "/api/canvas/import",
            json=dict(url=f"https://{host}/courses/4", token="secret-example"),
        )
        assert r.status_code == status
        assert "secret-example" not in r.text


def test_migration_preserves_original_data(tmp_path, monkeypatch):
    from pathlib import Path
    from alembic.config import Config
    from alembic import command
    from sqlalchemy import create_engine, text, inspect

    root = Path(__file__).resolve().parents[2] / "backend"
    url = "sqlite:///" + str(tmp_path / "legacy.db")
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config()  # Keep pytest logging intact when loading env.py.
    config.set_main_option("script_location", str(root / "app/migrations"))
    command.upgrade(config, "002")
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO resources (kind, locator, title, ingest_status) VALUES ('file','notes.md','Before','ready')"
            )
        )
    command.upgrade(config, "head")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT title,course_id FROM resources")).one() == (
            "Before",
            1,
        )
        assert conn.execute(text("SELECT id FROM courses")).scalar_one() == 1
        assert (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == "005"
        )
        for table in database.Base.metadata.tables:
            assert set(database.Base.metadata.tables[table].columns.keys()) == {
                c["name"] for c in inspect(conn).get_columns(table)
            }
