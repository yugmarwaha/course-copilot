"""Use the actual course dependency with isolated sessions."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app import database
from app.main import app
from app.models import Course


@pytest.fixture
def web(db, enqueued, monkeypatch, registry):
    db.add(Course(id=1, name="Original"))
    db.commit()
    monkeypatch.setattr(database, "engine", db.bind)
    monkeypatch.setattr(
        database,
        "SessionLocal",
        sessionmaker(bind=db.bind, autoflush=False, expire_on_commit=False),
    )
    with TestClient(app) as c:
        r = c.post("/api/courses", json={"name": "Geometry", "color": "jade"})
        assert r.status_code == 201 and r.json()["id"] == 2
        yield c
