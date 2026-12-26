"""The generic orchestrator — the harness's execution engine.

Multi-tag resolution, triggering, verification, caching/staleness, and
assembly all work end to end. Upstream dependencies (`optional_upstream_agents`)
are handled generically, so an agent dropped into `app/agents/` needs no
change here:

  * resolving upstream outputs, running a stale or missing upstream first,
    in topological order across the whole dependency graph
  * rejecting dependency cycles with `DependencyCycleError`
  * folding the consumed upstream run ids into the input fingerprint, so a
    run is stale when anything upstream of it is stale or has new output
  * the `on_upstream_update` trigger path (re-running dependents when an
    upstream's output changes)
"""

import hashlib
import json
import logging
from datetime import datetime
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.archetypes import validate_payload
from app.core.llm import BoundLlm, LlmClient
from app.core.manifest import AgentContext, AgentManifest, ResourceItemView
from app.core.registry import get_registry
from app.core.verifier import DEFAULT_POLICY, verify_item
from app.models import AgentRun, OutputItem, Resource, ResourceItem, ResourceItemTag

logger = logging.getLogger(__name__)


# ── Resource resolution ──────────────────────────────────────────────────────


@dataclass(slots=True)
class _Input:
    id: int
    resource_id: int
    kind: str
    locator: str
    path: str
    title: str
    content_text: str
    content_hash: str
    meta: dict
    tags: list[str]


def resolve_resources(db: Session, manifest: AgentManifest) -> dict[str, list[_Input]]:
    """Fetch each matching document once, even when several input tags match."""
    resolved = {tag: [] for tag in manifest.required_resource_tags}
    if not resolved:
        return resolved
    t, i = ResourceItemTag, ResourceItem
    matching = select(t.resource_item_id).where(t.tag.in_(resolved.keys()))
    tags = {}
    for item_id, tag in db.execute(
        select(t.resource_item_id, t.tag).where(t.resource_item_id.in_(matching))
    ):
        tags.setdefault(item_id, []).append(tag)
    if not tags:
        return resolved
    for row in db.execute(
        select(
            i.id,
            i.resource_id,
            Resource.kind,
            Resource.locator,
            i.path,
            i.title,
            i.content_text,
            i.content_hash,
            i.meta,
        )
        .join(i.resource)
        .where(i.id.in_(matching))
        .order_by(i.id)
    ):
        item = _Input(*row, sorted(tags.get(row.id, [])))
        for tag in item.tags:
            if tag in resolved:
                resolved[tag].append(item)
    return resolved


def _to_view(item: _Input) -> ResourceItemView:
    return ResourceItemView(
        id=item.id,
        resource_id=item.resource_id,
        kind=item.kind,
        locator=item.locator,
        path=item.path,
        title=item.title,
        content=item.content_text,
        tags=list(item.tags),
        meta=item.meta or {},
    )


# ── Caching / staleness ──────────────────────────────────────────────────────


def compute_fingerprint(
    manifest: AgentManifest,
    resolved: dict[str, list[_Input]],
    upstream_run_ids: dict[str, int],
    request: dict | None,
) -> str:
    """Hash of everything a run's output depends on.

    Two runs with equal fingerprints saw identical inputs, so a `cacheable`
    agent may serve the earlier verified result. Membership changes (a
    resource added, removed, or re-tagged), content changes, and edits to an
    item's metadata (lecture number, date) all alter the fingerprint; so does
    a different on_demand request payload. Metadata counts because agents
    read it, and the user can edit it without changing the content.
    """
    state = {
        "agent_id": manifest.agent_id,
        "items": sorted(
            (item.id, item.content_hash, item.meta or {})
            for items in resolved.values()
            for item in items
        ),
        "upstream": sorted(upstream_run_ids.items()),
        "request": request,
    }
    encoded = json.dumps(state, sort_keys=True, default=str)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _latest_materialized_run(db: Session, agent_id: str) -> AgentRun | None:
    """Latest succeeded run that actually holds output items (not a cache hit)."""
    return db.scalars(
        select(AgentRun)
        .where(
            AgentRun.agent_id == agent_id,
            AgentRun.status == "succeeded",
            AgentRun.from_cache.is_(False),
        )
        .order_by(AgentRun.id.desc())
        .limit(1)
    ).first()


def latest_output_run(db: Session, agent_id: str) -> AgentRun | None:
    """The run whose output the UI should display (resolving cache hits)."""
    latest = db.scalars(
        select(AgentRun)
        .where(AgentRun.agent_id == agent_id, AgentRun.status == "succeeded")
        .order_by(AgentRun.id.desc())
        .limit(1)
    ).first()
    if latest is None:
        return None
    if latest.from_cache and latest.reused_run_id is not None:
        return db.get(AgentRun, latest.reused_run_id)
    return latest


class DependencyCycleError(ValueError):
    """The agents' `optional_upstream_agents` declarations form a cycle."""


def _ancestors_in_order(manifest: AgentManifest) -> list[str]:
    """Installed agents `manifest` depends on, directly or not, dependencies first.

    An upstream that is not installed is skipped (it resolves to no output).
    The walk is iterative, so a chain of any depth cannot overflow the stack,
    and a cycle raises `DependencyCycleError` instead of looping.
    """
    registry = get_registry()
    installed = {a.manifest.agent_id: a.manifest for a in registry.all()}

    def installed_upstreams(m: AgentManifest) -> list[str]:
        # sorted + de-duplicated: the order must not depend on declaration order
        return sorted({u for u in m.optional_upstream_agents if u in installed})

    root = manifest.agent_id
    order: list[str] = []
    done: set[str] = set()
    on_path: list[str] = [root]
    stack = [(root, iter(installed_upstreams(manifest)))]
    while stack:
        node, children = stack[-1]
        for child in children:
            if child in done:
                continue
            if child in on_path:
                cycle = on_path[on_path.index(child) :] + [child]
                raise DependencyCycleError(
                    "dependency cycle between agents: " + " -> ".join(cycle)
                )
            on_path.append(child)
            stack.append((child, iter(installed_upstreams(installed[child]))))
            break
        else:
            stack.pop()
            on_path.pop()
            if node != root:
                done.add(node)
                order.append(node)
    return order


def _upstream_run_ids(db: Session, manifest: AgentManifest) -> dict[str, int]:
    """The run behind each installed upstream's current output, by agent id.

    One definition for the fingerprint in `request_run`, `is_stale` and
    `execute_run`, so all three agree. An upstream with no output yet is left
    out. A cache hit points at the run that holds the output, so re-serving
    unchanged output never changes the fingerprint.
    """
    registry = get_registry()
    ids: dict[str, int] = {}
    for upstream_id in sorted(set(manifest.optional_upstream_agents)):
        try:
            registry.get(upstream_id)
        except KeyError:
            continue
        run = latest_output_run(db, upstream_id)
        if run is not None:
            ids[upstream_id] = run.id
    return ids


def _fingerprint_inputs(db: Session, manifest: AgentManifest):
    # Match compute_fingerprint's input shape, without fetching file contents.
    resolved = {tag: [] for tag in manifest.required_resource_tags}
    rows = db.execute(
        select(
            ResourceItem.id,
            ResourceItem.content_hash,
            ResourceItem.meta,
            ResourceItemTag.tag,
        )
        .join(ResourceItemTag)
        .where(ResourceItemTag.tag.in_(resolved.keys()))
    )
    for row in rows:
        resolved[row.tag].append(row)
    return resolved


def _own_inputs_changed(db: Session, agent_id: str) -> bool:
    """True when the agent's last materialized run no longer matches its inputs.

    Looks only at this agent. `is_stale` adds the agents upstream of it.
    """
    manifest = get_registry().get(agent_id).manifest
    last = _latest_materialized_run(db, agent_id)
    if last is None:
        return True
    resolved = _fingerprint_inputs(db, manifest)
    current = compute_fingerprint(
        manifest, resolved, _upstream_run_ids(db, manifest), last.request_payload
    )
    return current != last.input_fingerprint


def _upstream_stale(db: Session, manifest: AgentManifest) -> bool:
    """True when any installed agent upstream of `manifest` is out of date.

    A cycle counts as stale: the dashboard must keep rendering, and the run
    itself fails with the cycle error.
    """
    try:
        ancestors = _ancestors_in_order(manifest)
    except DependencyCycleError:
        return True
    return any(_own_inputs_changed(db, a) for a in ancestors)


def is_stale(db: Session, agent_id: str) -> bool:
    """True when the latest materialized output no longer matches current inputs.

    Staleness travels down a chain: if A feeds B and B feeds C, a change to
    A's inputs makes C stale before B has even re-run.
    """
    manifest = get_registry().get(agent_id).manifest
    return _own_inputs_changed(db, agent_id) or _upstream_stale(db, manifest)


# ── Upstream dependencies ────────────────────────────────────────────────────


def resolve_upstream_outputs(
    db: Session,
    manifest: AgentManifest,
    llm: LlmClient | None = None,
    *,
    _propagate_exclude: frozenset[str] = frozenset(),
) -> tuple[dict[str, list[dict]], dict[str, int]]:
    """Resolve the outputs this agent's `optional_upstream_agents` provide.

    Every agent upstream of `manifest`, however deep, is brought up to date
    first, dependencies before dependents. Raises `DependencyCycleError` if
    the declarations form a cycle. An upstream that is not installed, or
    whose run fails, resolves to no output.

    Returns ({agent_id: [verified payloads]}, {agent_id: run_id}). The run ids
    feed the fingerprint, so the consuming run is stale when they change.

    `llm` runs any stale upstream. It defaults to a new `LlmClient`, which
    honors `LLM_BASE_URL` like the worker's client does.
    """
    ancestors = _ancestors_in_order(manifest)
    if not ancestors:
        return {}, {}

    # Everything in this group is refreshed here, so a refreshed upstream must
    # not re-queue a dependent that is about to run anyway.
    in_flight = frozenset(ancestors) | {manifest.agent_id} | _propagate_exclude
    for agent_id in ancestors:
        if not _own_inputs_changed(db, agent_id):
            continue
        if llm is None:
            llm = LlmClient()
        run = AgentRun(agent_id=agent_id, status="queued", trigger="upstream_update")
        db.add(run)
        db.commit()
        run = execute_run(db, llm, run.id, _propagate_exclude=in_flight)
        if run.status != "succeeded":
            logger.warning(
                "Upstream %r of %r failed (%s); it resolves to no output",
                agent_id,
                manifest.agent_id,
                run.error,
            )

    run_ids = _upstream_run_ids(db, manifest)
    outputs: dict[str, list[dict]] = {}
    for upstream_id, run_id in run_ids.items():
        run = db.get(AgentRun, run_id)
        outputs[upstream_id] = [
            item.payload
            for item in sorted(run.items, key=lambda i: i.position)
            if item.verification_status == "verified"
        ]
    return outputs, run_ids


def propagate_upstream_update(
    db: Session, agent_id: str, exclude: frozenset[str] = frozenset()
) -> list[AgentRun]:
    """Re-run dependents after this agent's output changed.

    Agents with trigger="on_upstream_update" that list `agent_id` as an
    upstream get a run through `request_run`, so the fingerprint still decides
    whether anything needs to run. One failing dependent does not stop the
    others. Agents in `exclude` are skipped: they are already being refreshed.
    """
    runs: list[AgentRun] = []
    for agent in get_registry().all():
        manifest = agent.manifest
        if (
            manifest.trigger == "on_upstream_update"
            and agent_id in manifest.optional_upstream_agents
            and manifest.agent_id not in exclude
        ):
            try:
                runs.append(
                    request_run(db, manifest.agent_id, trigger="upstream_update")
                )
            except Exception:
                db.rollback()
                logger.exception(
                    "Could not re-run %r after %r changed", manifest.agent_id, agent_id
                )
    return runs


# ── Triggering ───────────────────────────────────────────────────────────────


def resource_change_event(db: Session, changed_tags: set[str]) -> list[AgentRun]:
    """A resource was added, edited, re-tagged, or removed.

    Deterministic tag matching only — NO LLM call. This fires on every
    resource edit, so it has to stay cheap; the fingerprint check inside
    request_run() then decides whether anything actually needs to run.
    """
    runs: list[AgentRun] = []
    for agent in get_registry().all():
        manifest = agent.manifest
        if manifest.trigger != "on_resource_change":
            continue
        if changed_tags & set(manifest.required_resource_tags):
            runs.append(request_run(db, manifest.agent_id, trigger="resource_change"))
    return runs


# ── Run lifecycle ────────────────────────────────────────────────────────────


def request_run(
    db: Session,
    agent_id: str,
    trigger: str,
    request: dict | None = None,
    force: bool = False,
) -> AgentRun:
    """Entry point for all run requests (any trigger path).

    Applies the caching policy synchronously: a `cacheable` agent whose
    current input fingerprint matches its last verified run is served from
    cache (recorded as an AgentRun with from_cache=True; the cost
    report counts these). Otherwise the run is enqueued for the worker.

    `force=True` skips the cache check and always regenerates — the
    semantics of an explicit user "run/check now" button. Automatic
    triggers (resource-change events) never force, so caching still does
    its job there.
    """
    from app import worker  # local import: worker imports this module too

    manifest = get_registry().get(agent_id).manifest

    if manifest.cacheable and not force:
        last = _latest_materialized_run(db, agent_id)
        # A stale upstream means the stored output may be out of date even
        # when this agent's own fingerprint still matches.
        if last is not None and not _upstream_stale(db, manifest):
            resolved = _fingerprint_inputs(db, manifest)
            fingerprint = compute_fingerprint(
                manifest, resolved, _upstream_run_ids(db, manifest), request
            )
            if fingerprint == last.input_fingerprint:
                hit = AgentRun(
                    agent_id=agent_id,
                    status="succeeded",
                    trigger=trigger,
                    input_fingerprint=fingerprint,
                    from_cache=True,
                    reused_run_id=last.id,
                    request_payload=request,
                    verification_summary=last.verification_summary,
                    finished_at=datetime.utcnow(),
                )
                db.add(hit)
                db.commit()
                return hit

    run = AgentRun(
        agent_id=agent_id,
        status="queued",
        trigger=trigger,
        request_payload=request,
    )
    db.add(run)
    db.commit()

    from app.core.queue import enqueue

    enqueue("agents", worker.run_agent_job, run.id)
    return run


def execute_run(
    db: Session,
    llm: LlmClient,
    run_id: int,
    *,
    _propagate_exclude: frozenset[str] = frozenset(),
) -> AgentRun:
    """Execute one queued agent run: resolve → run → validate → verify → store.

    Stale upstream agents run first (see `resolve_upstream_outputs`).
    `_propagate_exclude` is for that nested call only.
    """
    run = db.get(AgentRun, run_id)
    if run is None:
        raise KeyError(f"no AgentRun with id {run_id}")
    agent = get_registry().get(run.agent_id)
    manifest = agent.manifest

    run.status = "running"
    run.started_at = datetime.utcnow()
    db.commit()

    try:
        resolved = resolve_resources(db, manifest)
        upstream_outputs, upstream_run_ids = resolve_upstream_outputs(
            db, manifest, llm, _propagate_exclude=_propagate_exclude
        )
        run.input_fingerprint = compute_fingerprint(
            manifest, resolved, upstream_run_ids, run.request_payload
        )

        ctx = AgentContext(
            resources={
                tag: [_to_view(i) for i in items] for tag, items in resolved.items()
            },
            upstream=upstream_outputs,
            request=run.request_payload,
            llm=BoundLlm(client=llm, db=db, agent_run_id=run.id),
            allowed_tools=list(manifest.tools),
        )
        drafts = agent.run(ctx)

        # Structural validation: archetype conformance + source_refs present.
        # A malformed item is an agent bug, not a grounding failure — fail
        # the run loudly rather than dropping quietly.
        payloads = [validate_payload(manifest.output_archetype, d) for d in drafts]

        run.status = "verifying"
        db.commit()

        dropped_notes: list[str] = []
        for position, payload in enumerate(payloads):
            verdict = verify_item(db, llm, payload, run.id, DEFAULT_POLICY)
            db.add(
                OutputItem(
                    agent_run_id=run.id,
                    archetype=manifest.output_archetype,
                    position=position,
                    payload=payload,
                    verification_status=verdict.status,
                    verification_attempts=verdict.attempts,
                    verifier_note=verdict.note,
                )
            )
            if verdict.status == "dropped":
                dropped_notes.append(verdict.note or "unsupported")

        run.verification_summary = {
            "items_total": len(payloads),
            "items_dropped": len(dropped_notes),
            "notes": dropped_notes,
        }
        run.status = "succeeded"
        run.finished_at = datetime.utcnow()
        db.commit()
    except Exception as exc:
        db.rollback()
        run.status = "failed"
        run.error = str(exc)
        run.finished_at = datetime.utcnow()
        db.commit()
        logger.exception("Agent run %s (%s) failed", run.id, run.agent_id)
        return run

    # The output is already stored, so a propagation failure must not turn
    # this run into a failed one.
    try:
        propagate_upstream_update(db, run.agent_id, _propagate_exclude)
    except Exception:
        db.rollback()
        logger.exception("Propagating the update of %r failed", run.agent_id)
    return run
