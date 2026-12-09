"""SecretStore: the token is encrypted at rest and errors tell the user what to do.

A plaintext token must never reach persisted state, so several
tests check raw bytes for the plaintext. test_secret_store.py covers the
repo-fetch path.
"""

import os
import random
import stat
import threading
import time

import pytest
from cryptography.fernet import Fernet

from app.core import secret_store
from app.core.ingestion.service import ingest_resource
from app.core.secret_store import SecretStore, SecretStoreError
from app.models import Credential, Resource
from tests.conftest import FakeLlm

TOKEN = "glpat-KNOWN-TOKEN-12345"


@pytest.fixture
def key_path(tmp_path):
    return tmp_path / "secrets" / "secret_store.key"


@pytest.fixture
def store(db, key_path):
    return SecretStore(db, key_path=key_path)


def test_saved_token_round_trips(store):
    store.save("gitlab-pat", TOKEN)

    assert store.get("gitlab-pat") == TOKEN


def test_plaintext_token_is_nowhere_at_rest(db, store, key_path):
    store.save("gitlab-pat", TOKEN)

    row = db.query(Credential).one()
    assert TOKEN.encode() not in row.encrypted_value
    assert TOKEN.encode() not in key_path.read_bytes()


def test_saving_again_replaces_the_token(db, store):
    store.save("gitlab-pat", "glpat-old")
    store.save("gitlab-pat", "glpat-new")

    assert store.get("gitlab-pat") == "glpat-new"
    assert db.query(Credential).count() == 1


def test_surrounding_whitespace_is_stripped(store):
    store.save("gitlab-pat", f"  {TOKEN}\n")

    assert store.get("gitlab-pat") == TOKEN


@pytest.mark.parametrize("token", ["", "   \n"])
def test_empty_token_is_rejected(store, token):
    with pytest.raises(ValueError):
        store.save("gitlab-pat", token)


@pytest.mark.parametrize("token", ["glpat a", "glpat\nb", "glpat\x00c", "x" * 1001])
def test_malformed_token_is_rejected(store, token):
    with pytest.raises(ValueError):
        store.save("gitlab-pat", token)


def test_missing_token_gives_an_actionable_error(store):
    with pytest.raises(SecretStoreError, match="No GitLab token is saved"):
        store.get("gitlab-pat")


def test_has_reports_whether_a_token_is_saved(store):
    assert store.has("gitlab-pat") is False

    store.save("gitlab-pat", TOKEN)

    assert store.has("gitlab-pat") is True


def test_changed_key_gives_an_actionable_error(store, key_path):
    store.save("gitlab-pat", TOKEN)
    key_path.write_bytes(Fernet.generate_key())

    with pytest.raises(SecretStoreError, match="can't be decrypted"):
        store.get("gitlab-pat")


def test_corrupt_key_file_gives_an_actionable_error(store, key_path):
    key_path.parent.mkdir(parents=True)
    key_path.write_bytes(b"not a key")

    with pytest.raises(SecretStoreError, match="not a valid key"):
        store.save("gitlab-pat", TOKEN)


def test_unusable_key_path_gives_an_actionable_error(db, tmp_path):
    # A folder where the key file should be. Works the same for root, unlike
    # permission bits, which CI's root user ignores.
    key_path = tmp_path / "secret_store.key"
    key_path.mkdir()

    with pytest.raises(SecretStoreError, match="can't be read or created"):
        SecretStore(db, key_path=key_path).save("gitlab-pat", TOKEN)


def test_key_file_is_created_owner_only(store, key_path):
    store.save("gitlab-pat", TOKEN)

    assert stat.S_IMODE(os.stat(key_path).st_mode) == 0o600


def test_second_store_reuses_the_existing_key(db, key_path):
    SecretStore(db, key_path=key_path).save("gitlab-pat", TOKEN)
    first_key = key_path.read_bytes()

    assert SecretStore(db, key_path=key_path).get("gitlab-pat") == TOKEN
    assert key_path.read_bytes() == first_key


def test_losing_the_creation_race_reads_the_winners_key(key_path, monkeypatch):
    winner_key = Fernet.generate_key()
    key_path.parent.mkdir(parents=True)
    key_path.write_bytes(winner_key)
    # Pretend the file did not exist yet when this process checked.
    monkeypatch.setattr(type(key_path), "exists", lambda self: False)

    assert secret_store._load_or_create_key(key_path) == winner_key
    assert list(key_path.parent.iterdir()) == [key_path]


def test_threads_creating_the_key_at_once_all_get_the_same_key(key_path, monkeypatch):
    real_generate = Fernet.generate_key

    def slow_generate():
        time.sleep(random.uniform(0, 0.01))
        return real_generate()

    monkeypatch.setattr(secret_store.Fernet, "generate_key", slow_generate)
    keys, errors = [], []

    def worker():
        try:
            keys.append(secret_store._load_or_create_key(key_path))
        except Exception as exc:  # noqa: BLE001 - the test records any failure
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert set(keys) == {key_path.read_bytes()}
    assert list(key_path.parent.iterdir()) == [key_path]


def test_private_repo_without_a_token_reports_the_actionable_error(
    db, monkeypatch, tmp_path
):
    monkeypatch.setenv("SECRET_KEY_PATH", str(tmp_path / "secret_store.key"))
    from app.config import get_settings

    get_settings.cache_clear()
    try:
        resource = Resource(
            kind="repo",
            locator="https://gitlab.example.com/example/team-repo.git",
            credential_ref="gitlab-pat",
            ingest_status="pending",
        )
        db.add(resource)
        db.commit()

        result = ingest_resource(db, FakeLlm({}), resource.id)

        assert result.ingest_status == "error"
        assert "No GitLab token is saved" in result.ingest_error
    finally:
        get_settings.cache_clear()


def test_token_never_appears_in_logs(store, caplog):
    with caplog.at_level("DEBUG"):
        store.save("gitlab-pat", TOKEN)
        store.get("gitlab-pat")

    assert TOKEN not in caplog.text
