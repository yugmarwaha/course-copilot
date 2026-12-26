"""Resolve all agent status and freshness from the same set of bulk reads."""

from sqlalchemy import case, func, select

from app.core.orchestrator import (
    _ancestors_in_order,
    compute_fingerprint,
    DependencyCycleError,
)
from app.core.registry import get_registry
from app.models import AgentRun, ResourceItem, ResourceItemTag
from app.schemas.api import AgentOut, AgentRunOut, ManifestOut


def agent_state(db):
    manifests = {a.manifest.agent_id: a.manifest for a in get_registry().all()}
    run = AgentRun
    success = run.status == "succeeded"
    ids = db.execute(
        select(
            run.agent_id,
            func.max(run.id),
            func.max(case((success, run.id))),
            func.max(case((success & run.from_cache.is_(False), run.id))),
        )
        .where(run.agent_id.in_(manifests.keys()))
        .group_by(run.agent_id)
    ).all()
    needed = {n for _, *group in ids for n in group if n is not None}
    records = (
        {r.id: r for r in db.scalars(select(run).where(run.id.in_(needed)))}
        if needed
        else {}
    )
    latest = {key: records[last] for key, last, _, _ in ids}
    material = {key: records[mid] for key, _, _, mid in ids if mid}
    outputs = {}
    for key, _, sid, _ in ids:
        if sid:
            r = records[sid]
            outputs[key] = r.reused_run_id if r.from_cache and r.reused_run_id else r.id
    missing = set(outputs.values()) - records.keys()
    if missing:
        records.update(
            {r.id: r for r in db.scalars(select(run).where(run.id.in_(missing)))}
        )
    tags = {t: [] for key in material for t in manifests[key].required_resource_tags}
    if tags:
        for row in db.execute(
            select(
                ResourceItem.id,
                ResourceItem.content_hash,
                ResourceItem.meta,
                ResourceItemTag.tag,
            )
            .join(ResourceItemTag)
            .where(ResourceItemTag.tag.in_(tags.keys()))
        ):
            tags[row.tag].append(row)
    changed = set(manifests) - material.keys()
    for key, last in material.items():
        m = manifests[key]
        upstream = {
            a: outputs[a]
            for a in m.optional_upstream_agents
            if a in outputs and outputs[a] in records
        }
        resolved = {t: tags[t] for t in m.required_resource_tags}
        if (
            compute_fingerprint(m, resolved, upstream, last.request_payload)
            != last.input_fingerprint
        ):
            changed.add(key)
    agents = []
    for key, m in manifests.items():
        try:
            stale = key in changed or any(a in changed for a in _ancestors_in_order(m))
        except DependencyCycleError:
            stale = True
        agents.append(
            AgentOut(
                manifest=ManifestOut(**m.model_dump()),
                latest_run=AgentRunOut.model_validate(latest[key])
                if key in latest
                else None,
                stale=stale,
            )
        )
    return agents, {k: records.get(v) for k, v in outputs.items()}
