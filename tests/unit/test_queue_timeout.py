"""queue.enqueue gives every job a timeout long enough for a full agent run."""

import pytest

from app.config import get_settings
from app.core import queue as queue_module


@pytest.fixture
def fake_rq(monkeypatch):
    """Swap RQ's Queue and the Redis connection for fakes; returns enqueue calls."""
    calls = []

    class FakeQueue:
        def __init__(self, name, connection):
            self.name = name

        def enqueue(self, func, *args, **kwargs):
            calls.append((self.name, func, args, kwargs))

    monkeypatch.setattr(queue_module, "Queue", FakeQueue)
    monkeypatch.setattr(queue_module, "_get_connection", lambda: object())
    get_settings.cache_clear()
    yield calls
    get_settings.cache_clear()


def _job(run_id):
    return run_id


def test_enqueue_passes_the_configured_job_timeout(fake_rq, monkeypatch):
    monkeypatch.setenv("JOB_TIMEOUT_SECONDS", "1234")

    queue_module.enqueue("agents", _job, 7)

    assert fake_rq == [("agents", _job, (7,), {"job_timeout": 1234})]


def test_default_job_timeout_is_900_seconds(fake_rq):
    queue_module.enqueue("agents", _job, 7)

    assert fake_rq[0][3]["job_timeout"] == 900


def test_caller_job_timeout_wins(fake_rq):
    queue_module.enqueue("ingestion", _job, 7, job_timeout=42)

    assert fake_rq[0][3] == {"job_timeout": 42}
