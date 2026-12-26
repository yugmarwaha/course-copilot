"""Repeatable offline timing of real read paths, using a temporary course."""

import os
import sys
import tempfile
import time
from statistics import median
from pathlib import Path

sys.path.insert(
    0,
    os.environ.get(
        "BENCH_BACKEND", str(Path(__file__).resolve().parents[1] / "backend")
    ),
)


def measure():
    from fastapi.testclient import TestClient
    from sqlalchemy import event
    from app.database import Base, engine, SessionLocal
    from app.main import app
    from app.models import (
        Course,
        Resource,
        ResourceItem,
        ResourceItemTag,
        AgentRun,
        QuizAttempt,
        QuizAttemptQuestion,
        Flashcard,
        StudyTask,
    )
    from app.core.registry import get_registry
    from app.core.orchestrator import (
        resolve_resources,
        compute_fingerprint,
        _upstream_run_ids,
        _to_view,
    )
    from app.core.retrieval import search
    from datetime import date, datetime

    stamp = datetime(2026, 1, 1)
    import json
    from hashlib import sha256

    assert engine.dialect.name == "sqlite"
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        db.add(Course(id=1, name="Benchmark"))
        for i in range(200):
            text = (
                f"Lecture {i}. Photosynthesis converts light energy into chemical energy. Chlorophyll absorbs light. "
                * 210
            )[:18000]
            db.add(
                Resource(
                    kind="file",
                    created_at=stamp,
                    updated_at=stamp,
                    locator=f"{i}.md",
                    ingest_status="ready",
                    items=[
                        ResourceItem(
                            created_at=stamp,
                            updated_at=stamp,
                            title=f"Lecture {i}",
                            content_text=text,
                            content_hash=sha256(text.encode()).hexdigest(),
                            tag_rows=[
                                ResourceItemTag(
                                    tag=[
                                        "schedule",
                                        "syllabus",
                                        "slides",
                                        "personal-notes",
                                        "reading",
                                        "project-spec",
                                    ][i % 6]
                                )
                            ],
                        )
                    ],
                )
            )
        for i in range(100):
            db.add(
                QuizAttempt(
                    created_at=stamp,
                    raw_request=f"Quiz {i}",
                    score=7,
                    questions=[
                        QuizAttemptQuestion(
                            topic="Plants",
                            question_payload={"question": "What is chlorophyll?"},
                            is_correct=j < 7,
                        )
                        for j in range(10)
                    ],
                )
            )
            db.add(Flashcard(front=str(i), back="Chlorophyll", due=date(2026, 1, 1)))
        if "--large" in sys.argv:
            for i in range(400):
                db.add(
                    Flashcard(
                        front=f"Prompt {i}",
                        back="Photosynthesis converts light energy into chemical energy. "
                        * 5,
                        due=date(2026, 1, 1),
                    )
                )
            for i in range(300):
                db.add(StudyTask(title=f"Review {i}", day=date(2026, 1, 1)))
        db.commit()
        for agent in sorted(
            get_registry().all(), key=lambda a: len(a.manifest.optional_upstream_agents)
        ):
            m = agent.manifest
            fp = compute_fingerprint(
                m, resolve_resources(db, m), _upstream_run_ids(db, m), None
            )
            db.add(
                AgentRun(
                    created_at=stamp,
                    agent_id=m.agent_id,
                    status="succeeded",
                    input_fingerprint=fp,
                )
            )
            db.commit()

    statements = 0

    @event.listens_for(engine, "before_cursor_execute")
    def count(*args):
        nonlocal statements
        statements += 1

    def bench(name, fn, repeats=15, reset=None):
        nonlocal statements
        statements = 0
        start = time.perf_counter_ns()
        value = fn()
        first = (time.perf_counter_ns() - start) / 1e6
        initial = statements
        digest = sha256(
            json.dumps(json.loads(value), sort_keys=True).encode()
        ).hexdigest()[:12]
        elapsed = []
        statements = 0
        for i in range(repeats):
            if reset:
                reset()
            start = time.perf_counter_ns()
            result = fn()
            elapsed.append((time.perf_counter_ns() - start) / 1e6)
            assert result == value
        print(
            f"{name:18} {len(value):7} bytes first {first:8.2f} ms {initial:4} SQL median {median(elapsed):8.2f} ms {statements // repeats:4} SQL  {digest}",
            flush=True,
        )

    with TestClient(app) as api:

        def read(url):
            r = api.get("/api/" + url)
            r.raise_for_status()
            return r.content

        from app.routers.dashboard import dashboard

        has_overview = hasattr(sys.modules[dashboard.__module__], "overview")

        def home():
            if has_overview:
                return read("overview")
            return (
                b"{"
                + b",".join(
                    b'"' + u.split("/")[0].encode() + b'":' + read(u)
                    for u in ("dashboard", "agents", "study", "costs/summary")
                )
                + b"}"
            )

        def prepare():
            with SessionLocal() as db:
                m = get_registry().get("concept_coverage_agent").manifest
                items = resolve_resources(db, m)
                return json.dumps(
                    [vars(_to_view(i)) for group in items.values() for i in group]
                ).encode()

        class Local:
            def embed(self, db, texts):
                return [
                    [b / 256 for b in sha256(t.encode()).digest()] * 8 for t in texts
                ]

        def retrieve():
            with SessionLocal() as db:
                return json.dumps(
                    search(db, Local(), "How does chlorophyll absorb light?")
                ).encode()

        if "--large" in sys.argv:
            from app.core.read_cache import _responses

            # Discard serialized snapshots outside the timer to measure fresh builds.
            for path in ["overview", "study", "resources", "quiz/attempts"]:
                bench(
                    "fresh " + path, lambda: read(path), reset=_responses.entries.clear
                )
            for path in ["overview?compact=true", "study?compact=true"]:
                bench(path, lambda: read(path), reset=_responses.entries.clear)
        bench("overview", home)
        for url in ["agents", "dashboard", "study", "resources", "quiz/attempts"]:
            bench(url, lambda: read(url))
        bench("agent inputs", prepare)
        bench("keyword retrieval", retrieve, 7)
        from app.config import get_settings

        get_settings().llm_provider = "openai"
        assert get_settings().use_openai
        statements = 0
        start = time.perf_counter_ns()
        retrieve()  # Persist identical passage vectors before timing hybrid reads.
        print(
            f"index passages {(time.perf_counter_ns() - start) / 1e6:.2f} ms {statements} SQL"
        )
        bench("hybrid retrieval", retrieve, 7)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as root:
        os.environ.update(
            APP_ENV="test",
            DATABASE_URL="sqlite:///" + root + "/bench.db",
            LLM_PROVIDER="gemini",
            OPENAI_API_KEY="",
            LLM_BASE_URL="",
        )
        measure()
