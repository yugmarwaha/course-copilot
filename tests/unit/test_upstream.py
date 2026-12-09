"""Upstream dependencies — ordering, cycles, optionality, staleness, propagation.

The agents here are stubs injected through a fake registry, which is what an
agent dropped into `app/agents/` looks like to the harness: a manifest
and a `run(ctx)`. Nothing in the core is edited to register them.
"""

from types import SimpleNamespace

import pytest

from app.core import orchestrator
from app.core.manifest import AgentManifest
from app.core.registry import RegisteredAgent
from app.models import AgentRun
from tests.conftest import FakeLlm, make_resource

JUDGE_OK = {"_JudgeResponse": {"supported": True, "reason": "cited text states it"}}
SYLLABUS_TEXT = "Late work loses 10 percent per day."
READING_TEXT = "Chapter 4 covers dependency graphs."


class StubRegistry:
    def __init__(self, agents: list[RegisteredAgent]) -> None:
        self._agents = {a.manifest.agent_id: a for a in agents}

    def get(self, agent_id: str) -> RegisteredAgent:
        if agent_id not in self._agents:
            raise KeyError(f"no registered agent with id {agent_id!r}")
        return self._agents[agent_id]

    def all(self) -> list[RegisteredAgent]:
        return sorted(self._agents.values(), key=lambda a: a.manifest.agent_id)


@pytest.fixture
def world(db, monkeypatch, enqueued):
    """Build stub agents and route the orchestrator to them.

    `build({"c": ["b"], "b": ["a"], "a": []})` registers each key with the
    listed upstreams. `world.ran` records the order agents ran in, and
    `world.seen[agent_id]` the upstream payloads each one was given.
    """
    ran: list[str] = []
    seen: dict[str, dict] = {}
    failing: set[str] = set()

    def build(graph, *, tags=None, triggers=None, cacheable=True):
        tags = tags or {}
        triggers = triggers or {}
        agents = []
        for agent_id, upstreams in graph.items():
            manifest = AgentManifest(
                agent_id=agent_id,
                display_name=agent_id,
                description=f"stub agent {agent_id}",
                required_resource_tags=tags.get(agent_id, ["syllabus"]),
                optional_upstream_agents=upstreams,
                output_archetype="text_block",
                trigger=triggers.get(agent_id, "on_demand"),
                cacheable=cacheable,
                dashboard_widget=False,
            )

            def run(ctx, agent_id=agent_id):
                ran.append(agent_id)
                seen[agent_id] = ctx.upstream
                if agent_id in failing:
                    raise RuntimeError(f"{agent_id} blew up")
                item = ctx.all_items()[0]
                return [
                    {
                        "heading": agent_id,
                        "body": f"upstream: {sorted(ctx.upstream)}",
                        "source_refs": [
                            {
                                "resource_item_id": item.id,
                                "excerpt": item.content[:20],
                            }
                        ],
                    }
                ]

            agents.append(RegisteredAgent(manifest, SimpleNamespace(run=run)))
        registry = StubRegistry(agents)
        monkeypatch.setattr(orchestrator, "get_registry", lambda: registry)
        return registry

    syllabus = make_resource(
        db,
        locator="https://example.edu/syllabus.html",
        items=[{"title": "Syllabus", "content": SYLLABUS_TEXT, "tags": ["syllabus"]}],
    )
    reading = make_resource(
        db,
        locator="https://example.edu/reading.html",
        items=[{"title": "Reading", "content": READING_TEXT, "tags": ["reading"]}],
    )
    return SimpleNamespace(
        build=build,
        ran=ran,
        seen=seen,
        failing=failing,
        llm=FakeLlm(JUDGE_OK),
        syllabus_item=syllabus.items[0],
        reading_item=reading.items[0],
    )


def _run(db, world, agent_id, **kwargs):
    run = orchestrator.request_run(db, agent_id, trigger="on_demand", **kwargs)
    return orchestrator.execute_run(db, world.llm, run.id)


# ── ordering ─────────────────────────────────────────────────────────────────


def test_chain_runs_upstreams_first_in_order(db, world):
    world.build({"c": ["b"], "b": ["a"], "a": []})
    run = _run(db, world, "c")
    assert run.status == "succeeded"
    assert world.ran == ["a", "b", "c"]


def test_agent_receives_verified_upstream_payloads(db, world):
    world.build({"b": ["a"], "a": []})
    _run(db, world, "b")
    assert [p["heading"] for p in world.seen["b"]["a"]] == ["a"]
    # only declared upstreams are passed, and the leaf gets none
    assert world.seen["a"] == {}


def test_diamond_runs_the_shared_upstream_once(db, world):
    world.build({"d": ["b", "c"], "b": ["a"], "c": ["a"], "a": []})
    _run(db, world, "d")
    assert world.ran.count("a") == 1
    assert world.ran[0] == "a"
    assert world.ran[-1] == "d"
    assert set(world.ran[1:3]) == {"b", "c"}


def test_order_does_not_depend_on_declaration_order(db, world):
    world.build({"d": ["c", "b"], "b": [], "c": ["b"]})
    _run(db, world, "d")
    assert world.ran == ["b", "c", "d"]


def test_very_deep_chain_has_no_recursion_limit(db, world):
    depth = 150
    graph = {f"n{i}": [f"n{i - 1}"] if i else [] for i in range(depth)}
    world.build(graph)
    run = _run(db, world, f"n{depth - 1}")
    assert run.status == "succeeded"
    assert world.ran == [f"n{i}" for i in range(depth)]


def test_fresh_upstream_is_not_run_again(db, world):
    world.build({"b": ["a"], "a": []})
    _run(db, world, "a")
    _run(db, world, "b")
    assert world.ran == ["a", "b"]


# ── cycles ───────────────────────────────────────────────────────────────────


def test_cycle_is_rejected_with_the_path(db, world):
    registry = world.build({"a": ["b"], "b": ["a"]})
    with pytest.raises(orchestrator.DependencyCycleError, match="a -> b -> a"):
        orchestrator.resolve_upstream_outputs(db, registry.get("a").manifest)


def test_cycle_fails_the_run_without_running_any_agent(db, world):
    world.build({"a": ["b"], "b": ["c"], "c": ["a"]})
    run = _run(db, world, "a")
    assert run.status == "failed"
    assert "cycle" in run.error
    assert "a -> b -> c -> a" in run.error
    assert world.ran == []


def test_self_dependency_is_a_cycle(db, world):
    world.build({"a": ["a"]})
    run = _run(db, world, "a")
    assert run.status == "failed"
    assert "a -> a" in run.error


def test_cycle_does_not_break_request_or_staleness_checks(db, world):
    world.build({"a": ["b"], "b": ["a"]})
    assert orchestrator.is_stale(db, "a") is True
    run = orchestrator.request_run(db, "a", trigger="on_demand")
    assert run.status == "queued"


def test_cycle_among_other_agents_does_not_block_a_clean_agent(db, world):
    world.build({"clean": [], "a": ["b"], "b": ["a"], "uses_clean": ["clean"]})
    assert _run(db, world, "uses_clean").status == "succeeded"


# ── optional upstreams ───────────────────────────────────────────────────────


def test_missing_upstream_resolves_to_no_output(db, world):
    registry = world.build({"b": ["ghost"]})
    outputs, run_ids = orchestrator.resolve_upstream_outputs(
        db, registry.get("b").manifest
    )
    assert (outputs, run_ids) == ({}, {})
    assert _run(db, world, "b").status == "succeeded"
    assert world.seen["b"] == {}


def test_failed_upstream_resolves_to_no_output(db, world):
    world.build({"b": ["a"], "a": []})
    world.failing.add("a")
    run = _run(db, world, "b")
    assert run.status == "succeeded"
    assert world.seen["b"] == {}
    assert db.query(AgentRun).filter_by(agent_id="a", status="failed").count() == 1


# ── caching and staleness ────────────────────────────────────────────────────


def test_unchanged_chain_is_served_from_cache(db, world):
    world.build({"c": ["b"], "b": ["a"], "a": []})
    first = _run(db, world, "c")
    calls = len(world.llm.calls)

    again = orchestrator.request_run(db, "c", trigger="on_demand")
    assert again.from_cache is True
    assert again.reused_run_id == first.id
    assert len(world.llm.calls) == calls
    assert world.ran == ["a", "b", "c"]
    assert orchestrator.is_stale(db, "c") is False


def test_staleness_travels_down_a_chain(db, world):
    # only `a` reads the syllabus; b and c read a resource that never changes
    world.build(
        {"c": ["b"], "b": ["a"], "a": []},
        tags={"a": ["syllabus"], "b": ["reading"], "c": ["reading"]},
    )
    _run(db, world, "c")
    assert orchestrator.is_stale(db, "c") is False

    from app.core.ingestion.extract import content_hash

    world.syllabus_item.content_text = "Late work is not accepted."
    world.syllabus_item.content_hash = content_hash("Late work is not accepted.")
    db.commit()

    # c's own inputs are untouched, yet c is stale because a is
    assert orchestrator._own_inputs_changed(db, "c") is False
    assert orchestrator.is_stale(db, "c") is True
    assert orchestrator.is_stale(db, "b") is True


def test_stale_upstream_blocks_a_cache_hit_and_reruns_the_chain(db, world):
    world.build(
        {"c": ["b"], "b": ["a"], "a": []},
        tags={"a": ["syllabus"], "b": ["reading"], "c": ["reading"]},
    )
    _run(db, world, "c")
    world.ran.clear()

    from app.core.ingestion.extract import content_hash

    world.syllabus_item.content_text = "Late work is not accepted."
    world.syllabus_item.content_hash = content_hash("Late work is not accepted.")
    db.commit()

    run = orchestrator.request_run(db, "c", trigger="on_demand")
    assert run.from_cache is False
    run = orchestrator.execute_run(db, world.llm, run.id)
    assert run.status == "succeeded"
    assert world.ran == ["a", "b", "c"]
    assert orchestrator.is_stale(db, "c") is False


def test_fingerprint_records_the_upstream_run_it_consumed(db, world):
    world.build({"b": ["a"], "a": []})
    run = _run(db, world, "b")
    upstream = orchestrator.latest_output_run(db, "a")
    manifest = orchestrator.get_registry().get("b").manifest
    resolved = orchestrator.resolve_resources(db, manifest)
    expected = orchestrator.compute_fingerprint(
        manifest, resolved, {"a": upstream.id}, None
    )
    assert run.input_fingerprint == expected
    assert run.input_fingerprint != orchestrator.compute_fingerprint(
        manifest, resolved, {}, None
    )


# ── propagation ──────────────────────────────────────────────────────────────


def test_on_upstream_update_agent_is_queued_when_upstream_finishes(db, world, enqueued):
    world.build({"a": [], "d": ["a"]}, triggers={"d": "on_upstream_update"})
    _run(db, world, "a")
    queued = db.query(AgentRun).filter_by(agent_id="d").all()
    assert [(r.status, r.trigger) for r in queued] == [("queued", "upstream_update")]
    assert ("agents", "run_agent_job", (queued[0].id,)) in enqueued


def test_dependent_that_is_already_running_is_not_queued_twice(db, world):
    world.build({"a": [], "d": ["a"]}, triggers={"d": "on_upstream_update"})
    run = _run(db, world, "d")  # d pulls a in, a finishes, d is mid-run
    assert run.status == "succeeded"
    assert db.query(AgentRun).filter_by(agent_id="d").count() == 1


def test_cache_hit_on_upstream_does_not_trigger_dependents(db, world, enqueued):
    world.build({"a": [], "d": ["a"]}, triggers={"d": "on_upstream_update"})
    _run(db, world, "a")
    before = len(enqueued)
    hit = orchestrator.request_run(db, "a", trigger="on_demand")
    assert hit.from_cache is True
    assert len(enqueued) == before


def test_agents_without_the_trigger_are_left_alone(db, world, enqueued):
    world.build({"a": [], "b": ["a"]})  # b is on_demand
    _run(db, world, "a")
    assert db.query(AgentRun).filter_by(agent_id="b").count() == 0
    assert len(enqueued) == 1  # only the request for `a` itself


def test_propagation_failure_does_not_fail_the_finished_run(db, world, monkeypatch):
    world.build({"a": [], "d": ["a"]}, triggers={"d": "on_upstream_update"})

    def boom(*args, **kwargs):
        raise RuntimeError("queue is down")

    monkeypatch.setattr(orchestrator, "request_run", boom)
    run = AgentRun(agent_id="a", status="queued", trigger="on_demand")
    db.add(run)
    db.commit()
    run = orchestrator.execute_run(db, world.llm, run.id)

    assert run.status == "succeeded"
    assert len(run.items) == 1
    assert orchestrator.latest_output_run(db, "a").id == run.id
