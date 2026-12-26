"""Opt-in live smoke test. Run through Docker as documented in tests/README.md.

Use synthetic material, temporary SQLite and inline worker jobs. This spends
provider tokens and must never be collected as part of the offline suite.
"""

import os
import tempfile


def smoke():
    with tempfile.TemporaryDirectory() as root:
        os.environ.update(
            APP_ENV="test", DATABASE_URL=f"sqlite:///{root}/test.db", UPLOAD_DIR=root
        )
        exercise()


def exercise():
    from fastapi.testclient import TestClient
    from app.database import Base, engine, SessionLocal
    from app.models import Course, LlmCall
    from app.main import app
    from app.core import queue
    from app.config import get_settings

    assert get_settings().use_openai and engine.dialect.name == "sqlite"
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        db.add(Course(id=1, name="Control"))
        db.commit()
    jobs = []
    queue.enqueue = lambda name, fn, *args, **kwargs: jobs.append((fn, args))

    def drain():
        while jobs:
            fn, args = jobs.pop(0)
            fn(*args)

    with TestClient(app) as api:
        owner = api.post("/api/courses", json={"name": "Geometry"}).json()["id"]
        api.headers["X-Course-Id"] = str(owner)
        for name, text in [
            ("schedule.md", "Course schedule: Geometry final exam on May 12, 2027."),
            (
                "notes.md",
                "My lecture notes, May 1, 2027. A square is a quadrilateral with four equal sides and four right angles. The area of a square is the square of its side length.",
            ),
        ]:
            api.post(
                "/api/resources/upload", files={"files": (name, text, "text/plain")}
            ).raise_for_status()
            drain()
        rows = api.get("/api/resources").json()
        assert len(rows) == 2 and all(r["ingest_status"] == "ready" for r in rows)
        print("Uploaded files", [r["items"][0]["tags"] for r in rows])
        assert api.get("/api/study").json()["deadlines"][0]["day"] == "2027-05-12"
        for question in [
            "How many equal sides does a square have?",
            "What about its area?",
        ]:
            result = api.post("/api/chat", json={"question": question})
            result.raise_for_status()
            assert result.json()["sources"], result.json()["answer"]
            print("Verified chat", result.json()["answer"][:100])
        for agent, text in [
            ("quiz_agent", "One multiple choice question on all material"),
            ("cheat_sheet_agent", "Geometry final exam"),
        ]:
            run = api.post(
                "/api/agents/" + agent + "/runs", json={"payload": {"text": text}}
            )
            run.raise_for_status()
            drain()
            run_id = run.json()["id"]
            status = api.get(f"/api/runs/{run_id}").json()
            assert status["status"] == "succeeded", status["error"]
            items = api.get("/api/agents/" + agent + "/output").json()["items"]
            print(agent, len(items), "verified items")
            assert items
            if agent == "quiz_agent":
                attempt = api.post("/api/quiz/attempts", json={"run_id": run_id}).json()
                answers = [
                    {"question_id": q["id"], "answer_index": None}
                    for q in attempt["questions"]
                ]
                api.post(
                    f"/api/quiz/attempts/{attempt['id']}/submit",
                    json={"answers": answers},
                ).raise_for_status()
                assert api.get("/api/study").json()["topics"]
        with SessionLocal(info={"course_id": owner}) as db:
            calls = db.query(LlmCall).all()
            assert sum(c.purpose == "embedding" for c in calls) == 3
            print(
                len(calls),
                "calls, estimated USD",
                round(sum(c.cost_usd for c in calls), 6),
            )
        api.headers["X-Course-Id"] = "1"
        assert all(
            api.get("/api/" + path).json() == []
            for path in ("quiz/attempts", "resources", "chat")
        )
        assert not any(api.get("/api/study").json().values())
        assert api.get("/api/costs/summary").json()["total_calls"] == 0
        print("Control course remained empty.")


if __name__ == "__main__":
    smoke()
