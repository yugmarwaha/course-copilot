# ADR-0007: Run upstream agents first, in order, and make staleness travel down the chain

- **Date:** 2026-11-05
- **Status:** accepted
- **Code:** `backend/app/core/orchestrator.py`

## Problem

An agent can list `optional_upstream_agents`. Any agent with
upstreams can be dropped into `app/agents/`, so the harness must handle every
dependency graph with no change to the agents. The cache must keep working:
a run that used upstream output is stale when that output changes, and
unchanged runs still come from cache.

## Decision

- **Order.** `_ancestors_in_order` walks the graph from the agent with a loop,
  not recursion, and returns every installed agent upstream of it,
  dependencies first. Depth cannot overflow the stack. Upstreams are sorted,
  so the order does not depend on how a manifest lists them.
- **Cycles.** The same walk raises `DependencyCycleError` (a `ValueError`)
  with the path, for example `a -> b -> a`. A self-dependency is a cycle. The
  run fails with that message. `request_run` and `is_stale` never raise it:
  `request_run` skips the cache and queues the run, and `is_stale` returns
  true, so the dashboard keeps rendering.
- **Running upstreams.** `resolve_upstream_outputs` goes through the ancestors
  in order and runs each one whose own inputs changed or that has no output.
  It runs them with `execute_run`, in the same worker job. It takes an
  optional `llm` and uses a new `LlmClient` if none is passed.
- **One definition of the upstream run ids.** `_upstream_run_ids` returns the
  run that holds each installed upstream's current output. `request_run`,
  `is_stale` and `execute_run` all use it. That fixes an earlier mismatch, where the first two
  passed `{}`.
- **Staleness.** `is_stale` is true if the agent's own fingerprint changed or
  any ancestor's did. A change to A's inputs makes C stale in A → B → C before
  B re-runs. `request_run` serves a cache hit only when no ancestor is stale.
- **Optional.** An upstream that is not installed is skipped. One whose run
  fails resolves to no output, and the consuming run goes on. The run id is
  missing from the fingerprint, so the consumer turns stale once the upstream
  succeeds.
- **Propagation.** After a run succeeds, `propagate_upstream_update` calls
  `request_run` for each `on_upstream_update` agent that lists it. The
  fingerprint still decides whether anything runs. A failure there is logged
  and does not mark the finished run `failed` (the second follow-up).
  Upstreams refreshed inside one resolution skip dependents in that group,
  so nothing is queued twice.

## Rejected

| Option | Why not |
|---|---|
| Recursive resolution | A deep chain hits the recursion limit, and cycle checks get tangled with running. |
| Enqueue stale upstreams and wait | The worker would wait on its own queue, and one worker would deadlock. |
| Fail the run when an upstream fails | The manifest says upstreams are optional. |
| Raise on a cycle in `is_stale` and `request_run` | The dashboard and the run API would return 500 for every agent in the cycle. |
| Check cycles when the registry loads | `registry.py` is fixed discovery code. |
| Hash upstream payloads, not run ids | Reads every item on every check. A re-run with the same output re-runs consumers, which is correct, because run ids already mark new output. |

## Consequences

- A request for one agent can run several agents and call the model for each.
  The runs show as `upstream_update` in the history.
- A cache hit for an upstream keeps its old run id, so consumers stay cached.
- A cycle shows only on a run's `error`. The dashboard shows the agents in it
  as stale.
- An upstream that needs an `on_demand` request payload runs with none.
