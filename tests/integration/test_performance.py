"""Regression checks for read batching, isolation and invalidation."""

from sqlalchemy import event

from app import database
from app.core import retrieval
from app.models import Resource, ResourceItem

SECOND = {"X-Course-Id": "2"}


def test_combined_read_matches_sections_and_reuses_snapshot(web, db):
    expected = {
        path.split("/")[0]: web.get("/api/" + path).json()
        for path in ("agents", "dashboard", "costs/summary", "study")
    }
    assert web.get("/api/overview").json() == expected
    calls = []

    def count(*args):
        calls.append(args[2])

    event.listen(db.bind, "before_cursor_execute", count)
    try:
        assert web.get("/api/overview").json() == expected
        assert len(calls) == 1
    finally:
        event.remove(db.bind, "before_cursor_execute", count)


def test_course_local_refresh_after_edit(web):
    def tasks(headers):
        return web.get("/api/overview", headers=headers).json()["study"]["tasks"]

    assert tasks({}) == tasks(SECOND) == []
    task = web.post(
        "/api/tasks", headers=SECOND, json={"title": "Read", "day": "2027-01-02"}
    ).json()
    assert tasks(SECOND)[0]["title"] == "Read"
    assert tasks({}) == []
    assert web.delete(f"/api/tasks/{task['id']}", headers=SECOND).status_code == 204
    assert tasks(SECOND) == []


def test_worker_changes_and_rollback_do_not_poison_search(web, db, monkeypatch):
    monkeypatch.setattr(retrieval.get_settings(), "llm_provider", "gemini")

    def lookup():
        with database.SessionLocal() as reader:
            return [row[2] for row in retrieval.search(reader, None, "plants")]

    assert lookup() == []
    assert web.get("/api/resources").json() == []
    item = ResourceItem(content_text="plants")
    resource = Resource(kind="file", locator="lecture", items=[item])
    db.add(resource)
    db.commit()
    assert lookup() == ["plants"]
    assert len(web.get("/api/resources").json()) == 1
    item.content_text = "uncommitted"
    db.flush()
    assert retrieval.search(db, None, "plants")[0][2] == "uncommitted"
    db.rollback()
    item.content_text = "trees"
    db.commit()
    assert lookup() == ["trees"]
    db.delete(resource)
    db.commit()
    assert lookup() == []
    assert web.get("/api/resources").json() == []


def test_conditional_overview_is_private_and_revalidated(web):
    path = "/api/overview"
    initial = web.get(path)
    headers = {"If-None-Match": initial.headers["etag"]}
    assert "X-Course-Id" in initial.headers["vary"]
    unchanged = web.get(path, headers=headers)
    assert unchanged.status_code == 304 and unchanged.content == b""
    assert web.get(path, headers=headers | SECOND).status_code == 200
    web.post(
        "/api/tasks", json={"title": "Read", "day": "2027-01-02"}
    ).raise_for_status()
    changed = web.get(path, headers=headers)
    assert changed.status_code == 200
    assert changed.json()["study"]["tasks"][0]["title"] == "Read"
    assert changed.headers["etag"] != initial.headers["etag"]


def test_library_reads_previews_and_citations_keep_full_text(web, db):
    text = "Résumé 🪴" * 1200
    item = ResourceItem(content_text=text)
    db.add(Resource(kind="file", locator="notes", items=[item]))
    db.commit()
    resource = web.get("/api/resources").json()[0]
    assert resource["items"][0]["content_preview"] == text[:300]
    assert web.get(f"/api/resource-items/{item.id}").json()["content"] == text


def test_compact_study_keeps_counts_and_omits_card_text(web):
    for day in ("2026-01-01", "2026-01-01", "2026-01-03"):
        web.post(
            "/api/cards",
            headers=SECOND,
            json={"front": "private prompt", "back": "answer", "today": day},
        ).raise_for_status()
    full = web.get("/api/study", headers=SECOND).json()
    deck = web.get("/api/cards", headers=SECOND).json()
    assert full.pop("cards") == deck
    assert web.get("/api/cards").json() == []
    compact = web.get("/api/study?compact=true", headers=SECOND).json()
    assert (
        web.get("/api/overview?compact=true", headers=SECOND).json()["study"] == compact
    )
    assert compact.pop("reviews_by_day") == {"2026-01-01": 2, "2026-01-03": 1}
    assert compact == full


def test_vector_batch_is_scoped_and_reused(web, monkeypatch):
    from app.models import PassageVector
    from sqlalchemy import select

    monkeypatch.setattr(retrieval.get_settings(), "llm_provider", "openai")
    monkeypatch.setattr(retrieval.get_settings(), "llm_base_url", "")

    class Embeddings:
        def embed(self, db, texts):
            return [[1.0, 0.0] if text == "plant 35" else [0.0, 1.0] for text in texts]

    with database.SessionLocal(info={"course_id": 2}) as db:
        db.add(
            Resource(
                kind="file",
                locator="notes",
                items=[ResourceItem(content_text=f"plant {i}") for i in range(70)],
            )
        )
        db.commit()
    writes = []

    def count(conn, cursor, sql, *args):
        if sql.startswith("INSERT INTO passage_vectors"):
            writes.append(sql)

    event.listen(database.engine, "before_cursor_execute", count)
    try:
        for _ in range(2):
            with database.SessionLocal(info={"course_id": 2}) as db:
                assert (
                    retrieval.search(db, Embeddings(), "plant 35")[0][2] == "plant 35"
                )
                assert len(db.scalars(select(PassageVector)).all()) == 70
        assert len(writes) == 2
        with database.SessionLocal() as db:
            assert not db.scalars(select(PassageVector)).all()
            assert retrieval.search(db, Embeddings(), "plant") == []
    finally:
        event.remove(database.engine, "before_cursor_execute", count)
