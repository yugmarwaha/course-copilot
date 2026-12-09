"""A URL with a login in it is never stored as a resource's locator.

A token pasted into a repo URL (`https://oauth2:TOKEN@host/...`) would sit in
plain text in `resources.locator` and show on the Resources page. The API
rejects it and points to the token box instead.
"""

import pytest
from fastapi.testclient import TestClient

from app.database import get_db
from app.main import app
from app.models import Resource

SECRET = "glpat-SECRET123"


@pytest.fixture
def client(db, enqueued, registry):
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


LOGIN_URLS = [
    f"https://oauth2:{SECRET}@gitlab.example.com/team/project.git",
    f"https://{SECRET}@gitlab.example.com/team/project.git",
    f"HTTPS://user:{SECRET}@example.edu/schedule.html",
]


@pytest.mark.parametrize("kind", ["repo", "url"])
@pytest.mark.parametrize("locator", LOGIN_URLS)
def test_creating_a_resource_with_a_login_in_its_url_is_rejected(
    client, db, enqueued, kind, locator
):
    response = client.post("/api/resources", json={"kind": kind, "locator": locator})

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "Private repo" in detail
    assert SECRET not in detail
    assert db.query(Resource).count() == 0
    assert enqueued == []


def test_changing_a_url_to_one_with_a_login_is_rejected(client, db, enqueued):
    created = client.post(
        "/api/resources",
        json={"kind": "repo", "locator": "https://gitlab.example.com/team/project.git"},
    ).json()
    enqueued.clear()

    response = client.patch(
        f"/api/resources/{created['id']}", json={"locator": LOGIN_URLS[0]}
    )

    assert response.status_code == 422
    assert SECRET not in response.json()["detail"]
    db.expire_all()
    assert db.get(Resource, created["id"]).locator.endswith("/team/project.git")
    assert SECRET not in db.get(Resource, created["id"]).locator
    assert enqueued == []


@pytest.mark.parametrize(
    "kind, locator",
    [
        ("repo", "https://gitlab.example.com/team/project.git"),
        ("url", "https://example.edu/page?contact=ta@example.edu"),
        ("url", "https://example.edu/people/@ta"),
        ("file", "/data/uploads/notes@week3.md"),
    ],
)
def test_urls_without_a_login_are_accepted(client, kind, locator):
    response = client.post("/api/resources", json={"kind": kind, "locator": locator})

    assert response.status_code == 201
    assert response.json()["locator"] == locator
