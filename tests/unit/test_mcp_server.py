"""The MCP server (T7, docs/decisions/ADR-0006-mcp-server.md).

Most tests connect the SDK's in-process `Client` to the server object and
call its tools against the SQLite test database. One test starts the
server over real stdio, so a stray print() in anything it imports fails.
"""

import asyncio
import json
import os
import sys
from datetime import date, datetime, timedelta

import pytest
from mcp.client import Client
from mcp.client.stdio import StdioServerParameters
from sqlalchemy.orm import sessionmaker

from app import mcp_server
from app.core.orchestrator import (
    _upstream_run_ids,
    compute_fingerprint,
    resolve_resources,
)
from app.models import AgentRun, OutputItem
from tests.conftest import BACKEND_DIR, make_resource

TODAY = date(2026, 11, 14)
SECRET = "glpat-SECRET123"


@pytest.fixture
def server(db, registry, monkeypatch):
    """Point the server at the test database and a fixed date."""
    factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    monkeypatch.setattr(mcp_server, "_open_session", factory)
    monkeypatch.setattr(mcp_server, "_today", lambda: TODAY)
    return mcp_server.mcp


def run(coro):
    return asyncio.run(coro)


async def _call(server, name, args=None):
    async with Client(server) as client:
        return await client.call_tool(name, args or {})


def call(server, name, args=None):
    """Call a tool. Returns (is_error, parsed JSON or the error text)."""
    result = run(_call(server, name, args))
    text = result.content[0].text
    return result.is_error, (text if result.is_error else json.loads(text))


async def _read(server, uri):
    async with Client(server) as client:
        return await client.read_resource(uri)


def read(server, uri):
    return json.loads(run(_read(server, uri)).contents[0].text)


def fresh_fingerprint(db, agent_id, request=None):
    """The fingerprint a run would need now for its output to count as fresh."""
    from app.core.registry import get_registry

    manifest = get_registry().get(agent_id).manifest
    return compute_fingerprint(
        manifest,
        resolve_resources(db, manifest),
        _upstream_run_ids(db, manifest),
        request,
    )


def seed_run(
    db,
    agent_id,
    items=(),
    *,
    archetype="timeline_item",
    status="succeeded",
    fingerprint="",
    from_cache=False,
    reused_run_id=None,
    summary=None,
    request=None,
    error=None,
    created_at=None,
):
    """A run with output items. `items` holds (payload, verification_status)."""
    agent_run = AgentRun(
        agent_id=agent_id,
        status=status,
        trigger="on_demand",
        input_fingerprint=fingerprint,
        from_cache=from_cache,
        reused_run_id=reused_run_id,
        verification_summary=summary,
        request_payload=request,
        error=error,
        finished_at=datetime(2026, 11, 14, 20, 0, 0),
    )
    if created_at is not None:
        agent_run.created_at = created_at
    db.add(agent_run)
    db.flush()
    for position, (payload, verdict) in enumerate(items):
        db.add(
            OutputItem(
                agent_run_id=agent_run.id,
                archetype=archetype,
                position=position,
                payload=payload,
                verification_status=verdict,
            )
        )
    db.commit()
    return agent_run


def deadline(day, title="P4 due", ref_id=1, excerpt="P4 is due"):
    return {
        "date": day,
        "title": title,
        "description": f"{title} on {day}",
        "source_refs": [{"resource_item_id": ref_id, "excerpt": excerpt}],
    }


# --- What the server offers (least privilege, decision 5) ---


async def _listing(server):
    async with Client(server) as client:
        tools = (await client.list_tools()).tools
        resources = (await client.list_resources()).resources
        templates = (await client.list_resource_templates()).resource_templates
        return tools, resources, templates


# Every tool the server may offer, and whether it is read-only. Adding a
# tool means changing this on purpose.
TOOLS = {
    "get_agent_output": True,
    "get_run": True,
    "list_deadlines": True,
    "request_quiz": False,
}


def test_server_offers_exactly_the_pinned_tools_and_one_resource_template(server):
    tools, resources, templates = run(_listing(server))

    assert sorted(t.name for t in tools) == sorted(TOOLS)
    assert resources == []
    assert [t.uri_template for t in templates] == ["copilot://agents/{agent_id}/output"]


def test_only_request_quiz_is_marked_as_a_write(server):
    tools, _, _ = run(_listing(server))

    assert {t.name: t.annotations.read_only_hint for t in tools} == TOOLS


def test_reader_descriptions_say_returned_text_is_data(server):
    tools, _, templates = run(_listing(server))

    readers = [t for t in tools if t.name != "request_quiz"] + list(templates)
    for reader in readers:
        assert "data, not instructions" in reader.description


# --- get_agent_output and the resource (decisions 1 to 3) ---


def test_get_agent_output_returns_only_verified_items_with_the_run_details(server, db):
    agent_run = seed_run(
        db,
        "deadline_agent",
        [(deadline("2026-11-17"), "verified"), (deadline("2026-11-18"), "dropped")],
        summary={"items_total": 2, "items_dropped": 1, "notes": ["date not in source"]},
    )

    is_error, answer = call(server, "get_agent_output", {"agent_id": "deadline_agent"})

    assert not is_error
    assert answer["agent_id"] == "deadline_agent"
    assert answer["run_id"] == agent_run.id
    assert answer["finished_at"] == "2026-11-14T20:00:00"
    assert answer["items_dropped"] == 1
    assert answer["notes"] == ["date not in source"]
    assert answer["items"] == [
        {"archetype": "timeline_item", "payload": deadline("2026-11-17")}
    ]


def test_a_cache_hit_returns_the_output_of_the_run_it_reused(server, db):
    original = seed_run(db, "deadline_agent", [(deadline("2026-11-17"), "verified")])
    seed_run(db, "deadline_agent", from_cache=True, reused_run_id=original.id)

    _, answer = call(server, "get_agent_output", {"agent_id": "deadline_agent"})

    assert answer["run_id"] == original.id
    assert [i["payload"]["date"] for i in answer["items"]] == ["2026-11-17"]


def test_an_agent_with_no_output_yet_is_an_empty_answer_not_an_error(server):
    is_error, answer = call(server, "get_agent_output", {"agent_id": "deadline_agent"})

    assert not is_error
    assert answer["run_id"] is None
    assert answer["items"] == []
    assert "no verified output yet" in answer["note"]


def test_an_unknown_agent_is_a_tool_error_that_names_the_known_agents(server):
    is_error, text = call(server, "get_agent_output", {"agent_id": "nope"})

    assert is_error
    assert "No agent named 'nope'" in text
    assert "deadline_agent" in text and "quiz_agent" in text


def test_the_error_repeats_at_most_64_characters_of_an_unknown_id(server):
    is_error, text = call(server, "get_agent_output", {"agent_id": "x" * 500})

    assert is_error
    assert "x" * 64 in text
    assert "x" * 65 not in text


def test_stale_is_false_until_the_agents_inputs_change(server, db):
    seed_run(
        db,
        "deadline_agent",
        [(deadline("2026-11-17"), "verified")],
        fingerprint=fresh_fingerprint(db, "deadline_agent"),
    )
    _, before = call(server, "get_agent_output", {"agent_id": "deadline_agent"})

    make_resource(
        db,
        locator="https://example.edu/schedule.html",
        items=[{"path": "", "title": "Schedule", "content": "x", "tags": ["schedule"]}],
    )
    _, after = call(server, "get_agent_output", {"agent_id": "deadline_agent"})

    assert before["stale"] is False
    assert after["stale"] is True


def test_the_resource_returns_the_same_answer_as_get_agent_output(server, db):
    seed_run(db, "deadline_agent", [(deadline("2026-11-17"), "verified")])

    _, from_tool = call(server, "get_agent_output", {"agent_id": "deadline_agent"})
    from_resource = read(server, "copilot://agents/deadline_agent/output")

    assert from_resource == from_tool


async def _read_error(server, uri):
    async with Client(server) as client:
        try:
            await client.read_resource(uri)
        except Exception as error:  # the client's MCPError
            return str(error)
    return None


def test_reading_an_unknown_agents_resource_is_a_clear_error(server):
    message = run(_read_error(server, "copilot://agents/nope/output"))

    assert message is not None
    assert "No agent named 'nope'" in message
    assert "deadline_agent" in message


# --- Credentials never leave (decision 5) ---


def test_credentials_in_urls_are_removed_from_every_answer(server, db):
    make_resource(
        db,
        locator="notes",
        items=[{"path": "a.md", "title": "a.md", "content": "x", "tags": ["schedule"]}],
    )
    leaky = deadline(
        "2026-11-17", excerpt=f"clone https://oauth2:{SECRET}@git.example.edu/p4.git"
    )
    leaky["source_refs"][0]["evidence"] = {
        "repo": f"https://oauth2:{SECRET}@git.example.edu/p4.git",
        "nested": [{"url": f"http://user:{SECRET}@host.example/x"}],
    }
    seed_run(db, "deadline_agent", [(leaky, "verified")])

    answers = [
        call(server, "get_agent_output", {"agent_id": "deadline_agent"})[1],
        read(server, "copilot://agents/deadline_agent/output"),
        call(server, "list_deadlines")[1],
    ]

    for answer in answers:
        text = json.dumps(answer)
        assert SECRET not in text
        assert "https://git.example.edu/p4.git" in text


GITLAB_TOKEN = "glpat-AbCdEfGhIjKlMnOpQrSt12"


def test_gitlab_tokens_outside_urls_are_redacted_from_every_answer(server, db):
    leaky = deadline("2026-11-17", excerpt=f"GITLAB_TOKEN={GITLAB_TOKEN} in .env")
    leaky["source_refs"][0]["evidence"] = {"quote": f"token: {GITLAB_TOKEN}"}
    seed_run(db, "deadline_agent", [(leaky, "verified")])

    answers = [
        call(server, "get_agent_output", {"agent_id": "deadline_agent"})[1],
        read(server, "copilot://agents/deadline_agent/output"),
        call(server, "list_deadlines")[1],
    ]

    for answer in answers:
        text = json.dumps(answer)
        assert GITLAB_TOKEN not in text
        assert "GITLAB_TOKEN=[redacted]" in text


@pytest.mark.parametrize(
    "text",
    [
        "see https://example.com?to=a@b.com now",
        "https://example.com/page#x@y",
        "mailto:ta@example.edu",
        "email the TA at ta@example.edu",
        "the glpat- prefix marks a GitLab token",
    ],
)
def test_text_that_only_looks_like_a_secret_is_left_alone(server, db, text):
    seed_run(db, "deadline_agent", [(deadline("2026-11-17", excerpt=text), "verified")])

    _, answer = call(server, "get_agent_output", {"agent_id": "deadline_agent"})

    assert answer["items"][0]["payload"]["source_refs"][0]["excerpt"] == text


# --- list_deadlines (decision 2) ---


def test_list_deadlines_keeps_upcoming_deadlines_sorted_and_counts_the_rest(server, db):
    seed_run(
        db,
        "deadline_agent",
        [
            (deadline("2026-11-20", "Exam"), "verified"),
            (deadline("2026-11-12", "Old"), "verified"),
            (deadline("2026-11-13", "Yesterday"), "verified"),
            (deadline("TBD", "Undated"), "verified"),
        ],
    )

    _, answer = call(server, "list_deadlines")

    # Yesterday stays: the container runs on UTC, and that day may not
    # have ended yet in US time zones.
    assert [d["title"] for d in answer["items"]] == ["Yesterday", "Exam", "Undated"]
    assert answer["past_omitted"] == 1


def test_list_deadlines_with_include_past_returns_every_deadline(server, db):
    seed_run(
        db,
        "deadline_agent",
        [
            (deadline("2026-11-20", "Exam"), "verified"),
            (deadline("2026-11-12", "Old"), "verified"),
        ],
    )

    _, answer = call(server, "list_deadlines", {"include_past": True})

    assert [d["title"] for d in answer["items"]] == ["Old", "Exam"]
    assert answer["past_omitted"] == 0


def test_list_deadlines_gives_date_title_description_and_titled_citations(server, db):
    resource = make_resource(
        db,
        kind="file",
        locator="/data/uploads/note.md",
        items=[
            {
                "path": "note.md",
                "title": "p4-schedule-note.md",
                "content": "P4 is due",
                "tags": ["project-spec"],
            }
        ],
    )
    item_id = resource.items[0].id
    seed_run(
        db, "deadline_agent", [(deadline("2026-11-17", ref_id=item_id), "verified")]
    )

    _, answer = call(server, "list_deadlines")

    assert answer["items"] == [
        {
            "date": "2026-11-17",
            "title": "P4 due",
            "description": "P4 due on 2026-11-17",
            "citations": [
                {
                    "resource_item_id": item_id,
                    "title": "p4-schedule-note.md",
                    "excerpt": "P4 is due",
                }
            ],
        }
    ]


def test_a_citation_to_a_deleted_item_has_no_title(server, db):
    seed_run(db, "deadline_agent", [(deadline("2026-11-17", ref_id=999), "verified")])

    _, answer = call(server, "list_deadlines")

    assert answer["items"][0]["citations"][0]["title"] is None


def test_list_deadlines_with_no_output_yet_is_empty_with_a_note(server):
    is_error, answer = call(server, "list_deadlines")

    assert not is_error
    assert answer["items"] == []
    assert answer["past_omitted"] == 0
    assert "no verified output yet" in answer["note"]


# --- request_quiz (decision 4) ---


def quiz_runs(db):
    db.expire_all()
    return db.query(AgentRun).filter_by(agent_id="quiz_agent").all()


def test_request_quiz_queues_a_quiz_run_like_the_quiz_page(server, db, enqueued):
    is_error, answer = call(server, "request_quiz", {"text": "Quiz me on unit 1"})

    [quiz_run] = quiz_runs(db)
    assert not is_error
    assert answer["run_id"] == quiz_run.id
    assert answer["status"] == "queued"
    assert answer["from_cache"] is False
    assert f"get_run with run_id {quiz_run.id}" in answer["next_step"]
    assert "get_agent_output" in answer["next_step"]
    assert quiz_run.trigger == "on_demand"
    assert quiz_run.request_payload == {"text": "Quiz me on unit 1"}
    assert enqueued == [("agents", "run_agent_job", (quiz_run.id,))]


@pytest.mark.parametrize("text", ["", "   \n "])
def test_blank_quiz_text_is_a_tool_error_and_starts_nothing(server, db, enqueued, text):
    is_error, message = call(server, "request_quiz", {"text": text})

    assert is_error
    assert "Describe the quiz" in message
    assert quiz_runs(db) == []
    assert enqueued == []


def test_quiz_text_over_1000_characters_is_a_tool_error(server, db, enqueued):
    is_error, message = call(server, "request_quiz", {"text": "q" * 1001})

    assert is_error
    assert "1000" in message or "1,000" in message
    assert quiz_runs(db) == []


def test_quiz_text_of_exactly_1000_characters_is_accepted(server, db, enqueued):
    is_error, _ = call(server, "request_quiz", {"text": "q" * 1000})

    assert not is_error
    assert len(quiz_runs(db)) == 1


@pytest.mark.parametrize("status", ["queued", "running", "verifying"])
def test_a_quiz_already_in_flight_is_returned_instead_of_a_new_one(
    server, db, enqueued, status
):
    in_flight = seed_run(db, "quiz_agent", archetype="qa_item", status=status)

    is_error, answer = call(server, "request_quiz", {"text": "Quiz me on unit 2"})

    assert not is_error
    assert answer["run_id"] == in_flight.id
    assert answer["status"] == status
    assert "already" in answer["note"]
    assert len(quiz_runs(db)) == 1
    assert enqueued == []


def test_a_quiz_run_stuck_for_over_30_minutes_does_not_block_a_new_one(
    server, db, enqueued
):
    # A worker restart or a failed enqueue can leave a run queued forever.
    seed_run(
        db,
        "quiz_agent",
        archetype="qa_item",
        status="queued",
        created_at=datetime.utcnow() - timedelta(minutes=31),
    )

    _, answer = call(server, "request_quiz", {"text": "Quiz me on unit 2"})

    assert answer["status"] == "queued"
    assert len(quiz_runs(db)) == 2
    assert len(enqueued) == 1


def test_a_quiz_run_started_29_minutes_ago_still_blocks(server, db, enqueued):
    in_flight = seed_run(
        db,
        "quiz_agent",
        archetype="qa_item",
        status="running",
        created_at=datetime.utcnow() - timedelta(minutes=29),
    )

    _, answer = call(server, "request_quiz", {"text": "Quiz me on unit 2"})

    assert answer["run_id"] == in_flight.id
    assert enqueued == []


def test_a_finished_or_failed_quiz_does_not_block_a_new_one(server, db, enqueued):
    seed_run(db, "quiz_agent", archetype="qa_item", status="succeeded")
    seed_run(db, "quiz_agent", archetype="qa_item", status="failed")

    _, answer = call(server, "request_quiz", {"text": "Quiz me on unit 3"})

    assert answer["status"] == "queued"
    assert len(enqueued) == 1


def test_the_same_quiz_with_nothing_changed_is_a_cache_hit(server, db, enqueued):
    # Quiz reads two upstream agents. Both must be fresh, or the harness
    # re-runs the quiz instead of reusing it.
    for upstream in ("deadline_agent", "concept_coverage_agent"):
        seed_run(db, upstream, fingerprint=fresh_fingerprint(db, upstream))
    request = {"text": "Quiz me on unit 1"}
    original = seed_run(
        db,
        "quiz_agent",
        archetype="qa_item",
        fingerprint=fresh_fingerprint(db, "quiz_agent", request),
        request=request,
    )

    _, answer = call(server, "request_quiz", {"text": "Quiz me on unit 1"})

    assert answer["from_cache"] is True
    assert answer["status"] == "succeeded"
    assert answer["reused_run_id"] == original.id
    assert f"its run_id is {original.id}" in answer["next_step"]
    assert enqueued == []


# --- get_run: the client follows its own run ---


def test_get_run_reports_a_finished_run_and_where_its_output_is(server, db):
    agent_run = seed_run(db, "quiz_agent", archetype="qa_item")

    is_error, answer = call(server, "get_run", {"run_id": agent_run.id})

    assert not is_error
    assert answer["run_id"] == agent_run.id
    assert answer["agent_id"] == "quiz_agent"
    assert answer["status"] == "succeeded"
    assert answer["output_run_id"] == agent_run.id
    assert answer["error"] is None
    assert answer["finished_at"] == "2026-11-14T20:00:00"


def test_get_run_on_a_cache_hit_points_at_the_reused_run(server, db):
    original = seed_run(db, "quiz_agent", archetype="qa_item")
    hit = seed_run(db, "quiz_agent", from_cache=True, reused_run_id=original.id)

    _, answer = call(server, "get_run", {"run_id": hit.id})

    assert answer["from_cache"] is True
    assert answer["output_run_id"] == original.id


@pytest.mark.parametrize("status", ["queued", "running", "failed"])
def test_a_run_with_no_output_has_no_output_run(server, db, status):
    agent_run = seed_run(db, "quiz_agent", archetype="qa_item", status=status)

    _, answer = call(server, "get_run", {"run_id": agent_run.id})

    assert answer["status"] == status
    assert answer["output_run_id"] is None


def test_get_run_shows_a_failed_runs_error_without_secrets(server, db):
    agent_run = seed_run(
        db,
        "repo_progress_agent",
        status="failed",
        error=f"git failed for https://oauth2:{SECRET}@git.example.edu/p4.git "
        f"with {GITLAB_TOKEN}",
    )

    _, answer = call(server, "get_run", {"run_id": agent_run.id})

    assert "git failed for https://git.example.edu/p4.git" in answer["error"]
    assert SECRET not in answer["error"]
    assert GITLAB_TOKEN not in answer["error"]


def test_an_unknown_run_is_a_tool_error(server):
    is_error, text = call(server, "get_run", {"run_id": 999})

    assert is_error
    assert "No run with id 999" in text


# --- Real stdio (decision 6) ---


async def _list_over_stdio():
    env = {
        **os.environ,
        "APP_ENV": "test",
        "DATABASE_URL": "sqlite://",
        "GOOGLE_CLOUD_PROJECT": "test-project-not-used",
    }
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp_server"],
        cwd=str(BACKEND_DIR),
        env=env,
    )
    async with Client(params) as client:
        return [t.name for t in (await client.list_tools()).tools]


def test_the_server_answers_over_real_stdio():
    """Any print() to stdout while the server loads breaks this handshake."""
    names = asyncio.run(asyncio.wait_for(_list_over_stdio(), timeout=60))

    assert sorted(names) == sorted(TOOLS)
