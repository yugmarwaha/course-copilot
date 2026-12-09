"""Credential endpoints: save and check the token, never return or log it."""

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.database import get_db
from app.main import app
from app.models import Credential

TOKEN = "glpat-KNOWN-TOKEN-12345"
URL = "/api/credentials/gitlab-pat"


@pytest.fixture
def client(db, enqueued, registry, monkeypatch, tmp_path):
    monkeypatch.setenv("SECRET_KEY_PATH", str(tmp_path / "secret_store.key"))
    get_settings.cache_clear()
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def test_status_is_false_before_a_save(client):
    response = client.get(URL)

    assert response.status_code == 200
    assert response.json() == {"credential_ref": "gitlab-pat", "saved": False}


def test_save_then_status_is_true_and_never_echoes_the_token(client):
    saved = client.put(URL, json={"token": TOKEN})
    status = client.get(URL)

    assert saved.status_code == 204
    assert status.json()["saved"] is True
    assert TOKEN not in saved.text + status.text


def test_saved_token_is_encrypted_in_the_database(client, db):
    client.put(URL, json={"token": TOKEN})

    assert TOKEN.encode() not in db.query(Credential).one().encrypted_value


@pytest.mark.parametrize("token", ["", "   "])
def test_empty_token_is_rejected(client, token):
    response = client.put(URL, json={"token": token})

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("token", "reason"),
    [("glpat a b", "spaces or control characters"), ("x" * 1001, "longer than")],
)
def test_malformed_token_is_rejected_with_its_reason(client, token, reason):
    response = client.put(URL, json={"token": token})

    assert response.status_code == 422
    assert reason in response.json()["detail"]
    assert token not in response.json()["detail"]


@pytest.mark.parametrize("method", ["get", "put"])
def test_unknown_credential_is_not_found(client, method):
    response = getattr(client, method)(
        "/api/credentials/aws-key",
        **({"json": {"token": TOKEN}} if method == "put" else {}),
    )

    assert response.status_code == 404


def test_corrupt_key_file_returns_the_fix_not_a_bare_error(client, tmp_path):
    (tmp_path / "secret_store.key").write_bytes(b"not a key")

    response = client.put(URL, json={"token": TOKEN})

    assert response.status_code == 500
    assert "not a valid key" in response.json()["detail"]
    assert TOKEN not in response.text
