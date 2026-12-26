import { usePolling } from "../lib/usePolling";
import { GitBranch, RefreshCw } from "lucide-react";
import { Link } from "react-router-dom";
import { Notice, Assignments } from "./Study";
import { useCallback, useEffect, useState } from "react";
import { api, type Agent, type AgentOutput, type ToolCall } from "../lib/api";
import { SourceRefs } from "../archetypes/SourceRefs";

const AGENT_ID = "repo_progress_agent";
const FINISHED = new Set(["succeeded", "failed"]);

export function AssignmentTracker() {
  // undefined = still loading; null = the agent is not registered.
  const [agent, setAgent] = useState<Agent | null | undefined>(undefined);
  const [output, setOutput] = useState<AgentOutput | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [checkError, setCheckError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const refresh = useCallback(async () => {
    try {
      // The output route returns 404 for an unregistered agent, so keep that
      // error until the agent list says whether it matters.
      const [agents, outputOrError] = await Promise.all([
        api.agents(),
        api.agentOutput(AGENT_ID).catch((e: unknown) => e as Error),
      ]);
      const found =
        agents.find((a) => a.manifest.agent_id === AGENT_ID) ?? null;
      if (found && outputOrError instanceof Error) throw outputOrError;
      setAgent(found);
      setOutput(found ? (outputOrError as AgentOutput) : null);
      setLoadError(null);
    } catch (e) {
      setLoadError(String(e));
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);
  usePolling(refresh);

  async function checkNow() {
    setSubmitting(true);
    setCheckError(null);
    try {
      // Forces a fresh run, bypassing the cache.
      await api.triggerRun(AGENT_ID, undefined, true);
      await refresh();
    } catch (e) {
      setCheckError(String(e));
    } finally {
      setSubmitting(false);
    }
  }

  const latest = agent?.latest_run ?? null;
  const inProgress = latest !== null && !FINISHED.has(latest.status);
  const failedRun =
    latest?.status === "failed" && latest.id !== output?.run?.id
      ? latest
      : null;

  const items = output?.items ?? [];
  const dropped = output?.run?.verification_summary?.items_dropped ?? 0;

  return (
    <div className="stack">
      <div className="between">
        <h1>Assignments</h1>
        <Link to="/planner" className="secondary">
          Manage tasks
        </Link>
      </div>
      <Assignments />
      <section className="panel stack">
        <div className="between">
          <h2 className="row">
            <span className="tool-mark">
              <GitBranch />
            </span>
            Repository progress
          </h2>
          <button
            className="secondary"
            disabled={!agent || submitting || inProgress}
            onClick={checkNow}
          >
            <RefreshCw />
            {inProgress ? "Checking…" : "Check now"}
          </button>
        </div>
        <p className="muted">
          Compare commits and files against deadlines from the past 7 days and
          the next 30.
        </p>
        <Notice text={loadError || checkError || failedRun?.error || ""} />
        {agent === null && <p>Repository tracking is unavailable.</p>}
        {agent?.stale && output?.run && (
          <small>Materials have changed since the last check.</small>
        )}
        {dropped > 0 && <small>{dropped} unverified items left out</small>}
        {agent && !items.length && !inProgress && (
          <div className="quiet">
            <strong>
              {output?.run ? "No matching assignments" : "Connect a project"}
            </strong>
            <small>
              Add a schedule and a GitLab repository tagged project-code.
            </small>
            <Link to="/resources" className="textlink">
              Open resources
            </Link>
          </div>
        )}
        {items.map(({ id, payload: p }) => (
          <article className="entry" key={id}>
            <div className="between">
              <h3>{String(p.label)}</h3>
              <span className="badge" data-state={p.state}>
                {String(p.state || "unknown").replaceAll("_", " ")}
              </span>
            </div>
            <small>
              {String(
                p.due_date ||
                  p.source_refs.find((s) => s.evidence?.due_date)?.evidence
                    ?.due_date ||
                  "",
              )}
            </small>
            <p>{String(p.detail || "")}</p>
            <SourceRefs refs={p.source_refs} />
            {p.source_refs.some((s) => s.evidence) && (
              <details className="trace">
                <summary>Repository evidence</summary>
                {p.source_refs.map(
                  (s, i) =>
                    s.evidence && (
                      <dl key={i}>
                        {Object.entries(s.evidence).map(([k, v]) => (
                          <div key={k}>
                            <dt>{k.replaceAll("_", " ")}</dt>
                            <dd>
                              {Array.isArray(v) ? v.join("\n") : String(v)}
                            </dd>
                          </div>
                        ))}
                      </dl>
                    ),
                )}
              </details>
            )}
          </article>
        ))}
        {output?.run && <Trace key={output.run.id} id={output.run.id} />}
        {failedRun && <Trace key={failedRun.id} id={failedRun.id} failed />}
      </section>
    </div>
  );
}
function Trace({ id, failed }: { id: number; failed?: boolean }) {
  const [rows, setRows] = useState<ToolCall[]>();
  const [error, setError] = useState("");
  useEffect(() => {
    api
      .runToolCalls(id)
      .then(setRows)
      .catch(() => setError("Could not load tool history."));
  }, [id]);
  return (
    <details className="trace">
      <summary>
        {failed ? "Failed run" : "Run"} #{id} · {rows?.length || 0} tool calls
      </summary>
      <Notice text={error} />
      {rows?.map((r) => (
        <article className="entry" key={r.id}>
          <div className="between">
            <strong>
              {r.step}. {r.name}
            </strong>
            <span className="badge" data-state={r.status}>
              {r.status}
            </span>
          </div>
          <code>{JSON.stringify(r.args)}</code>
          <pre className="excerpt">{r.result_preview}</pre>
        </article>
      ))}
    </details>
  );
}
