"""repo_fetch: a refused login gives a fix-it message and git never waits for a password."""

import subprocess
from pathlib import Path

import pytest

from app.config import get_settings
from app.core.ingestion import repo_fetch

TOKEN = "glpat-KNOWN-TOKEN-12345"
URL = "https://git.example.edu/team/private.git"


class FakeGit:
    def __init__(self, returncode, stderr):
        self.returncode, self.stderr, self.stdout = returncode, stderr, ""


@pytest.fixture
def run_git(db, monkeypatch, tmp_path):
    """Run clone_or_pull against a fake git that fails with `stderr`."""
    monkeypatch.setenv("REPO_CLONE_DIR", str(tmp_path))
    get_settings.cache_clear()
    seen_env = {}

    def run(stderr, token):
        def fake_run(cmd, **kwargs):
            seen_env.update(kwargs.get("env") or {})
            return FakeGit(128, stderr)

        monkeypatch.setattr(repo_fetch.subprocess, "run", fake_run)

        class StubStore:
            def __init__(self, db):
                pass

            def get(self, ref):
                return TOKEN

        monkeypatch.setattr(repo_fetch, "SecretStore", StubStore)
        with pytest.raises(RuntimeError) as error:
            repo_fetch.clone_or_pull(db, URL, "gitlab-pat" if token else None)
        return str(error.value), seen_env

    yield run
    get_settings.cache_clear()


def test_rejected_token_says_to_replace_it(run_git):
    message, _ = run_git(f"fatal: Authentication failed for '{URL}/'", token=True)

    assert "rejected the saved token" in message
    assert "Replace it on the Resources page" in message
    assert TOKEN not in message


def test_login_needed_without_a_token_says_to_mark_it_private(run_git):
    message, _ = run_git(
        "fatal: could not read Username for 'https://git.example.edu': "
        "terminal prompts disabled",
        token=False,
    )

    assert "needs a login" in message
    assert "Private repo checked" in message


def test_other_git_failures_keep_gits_own_message(run_git):
    message, _ = run_git("fatal: repository not found", token=True)

    assert "git failed for" in message
    assert "repository not found" in message


def test_git_never_waits_for_a_typed_password(run_git):
    _, env = run_git("fatal: repository not found", token=False)

    assert env["GIT_TERMINAL_PROMPT"] == "0"


def test_hung_git_times_out_with_a_clear_message(db, monkeypatch, tmp_path):
    monkeypatch.setenv("REPO_CLONE_DIR", str(tmp_path))
    monkeypatch.setenv("GIT_TIMEOUT_SECONDS", "7")
    get_settings.cache_clear()
    seen = {}

    def hung_git(cmd, **kwargs):
        seen.update(kwargs)
        # TimeoutExpired carries the command, which could hold secrets in
        # other callers; the message must not echo it or the token.
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"), stderr=TOKEN)

    class StubStore:
        def __init__(self, db):
            pass

        def get(self, ref):
            return TOKEN

    monkeypatch.setattr(repo_fetch.subprocess, "run", hung_git)
    monkeypatch.setattr(repo_fetch, "SecretStore", StubStore)
    try:
        with pytest.raises(RuntimeError) as error:
            repo_fetch.clone_or_pull(db, URL, "gitlab-pat")
    finally:
        get_settings.cache_clear()

    message = str(error.value)
    assert seen["timeout"] == 7
    assert URL in message
    assert "7 seconds" in message
    assert "GIT_TIMEOUT_SECONDS" in message
    assert TOKEN not in message


def _hang_git(monkeypatch, tmp_path, on_run=lambda cmd: None):
    """Point clones at tmp_path and make every git call time out after `on_run`."""
    monkeypatch.setenv("REPO_CLONE_DIR", str(tmp_path))
    get_settings.cache_clear()

    def hung_git(cmd, **kwargs):
        on_run(cmd)
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))

    monkeypatch.setattr(repo_fetch.subprocess, "run", hung_git)


def test_timed_out_clone_leaves_no_partial_clone(db, monkeypatch, tmp_path):
    def start_clone(cmd):
        # git creates dest/.git early, then is killed mid-download.
        (Path(cmd[-1]) / ".git").mkdir(parents=True)

    _hang_git(monkeypatch, tmp_path, start_clone)
    try:
        dest = repo_fetch.local_clone_path(URL)
        with pytest.raises(RuntimeError):
            repo_fetch.clone_or_pull(db, URL, None)
    finally:
        get_settings.cache_clear()

    # Gone, so the next attempt clones fresh instead of pulling a broken clone.
    assert not dest.exists()


def test_timed_out_pull_keeps_the_existing_clone(db, monkeypatch, tmp_path):
    _hang_git(monkeypatch, tmp_path)
    try:
        dest = repo_fetch.local_clone_path(URL)
        (dest / ".git").mkdir(parents=True)
        with pytest.raises(RuntimeError):
            repo_fetch.clone_or_pull(db, URL, None)
    finally:
        get_settings.cache_clear()

    assert (dest / ".git").exists()
