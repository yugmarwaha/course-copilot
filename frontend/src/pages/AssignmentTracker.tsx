import { useCallback, useEffect, useId, useState } from "react";
import {
  api,
  type Agent,
  type AgentOutput,
  type OutputItem,
  type SourceRef,
  type ToolCall,
} from "../lib/api";
import { SourceRefs } from "../archetypes/SourceRefs";

const AGENT_ID = "repo_progress_agent";
const FINISHED = new Set(["succeeded", "failed"]);

const stateStyles: Record<string, string> = {
  done: "bg-emerald-100 dark:bg-emerald-900/50 text-emerald-700 dark:text-emerald-300",
  on_track: "bg-blue-100 dark:bg-blue-900/50 text-blue-700 dark:text-blue-300",
  behind: "bg-red-100 dark:bg-red-900/50 text-red-700 dark:text-red-300",
  not_started: "bg-slate-200 dark:bg-slate-700 text-slate-700 dark:text-slate-200",
};

const stateLabels: Record<string, string> = {
  done: "done",
  on_track: "on track",
  behind: "behind",
  not_started: "not started",
};

const callStatusStyles: Record<string, string> = {
  ok: "bg-emerald-100 dark:bg-emerald-900/50 text-emerald-700 dark:text-emerald-300",
  not_allowed: "bg-amber-100 dark:bg-amber-900/50 text-amber-700 dark:text-amber-300",
  refused: "bg-amber-100 dark:bg-amber-900/50 text-amber-700 dark:text-amber-300",
  error: "bg-red-100 dark:bg-red-900/50 text-red-700 dark:text-red-300",
};

const grayBadge = "bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400";
const panel =
  "rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm";
const muted = "text-sm text-slate-500 dark:text-slate-400";

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.map(String) : [];
}

function formatDate(iso: string): string {
  const date = new Date(iso + "T00:00:00");
  return isNaN(date.getTime()) ? iso : date.toLocaleDateString();
}

/** The card's due date: the payload field, else the first evidence that carries one. */
function dueDateOf(payload: OutputItem["payload"]): string | null {
  if (typeof payload.due_date === "string") return payload.due_date;
  const found = payload.source_refs.find((ref) => typeof ref.evidence?.due_date === "string");
  return found ? String(found.evidence?.due_date) : null;
}

/** The repo evidence a card cites: the repo, commit lines, paths, a quote, or an absence check. */
function Evidence({ refs }: { refs: SourceRef[] }) {
  const withEvidence = refs.filter((ref) => ref.evidence);
  if (withEvidence.length === 0) return <p className={muted}>No repo evidence attached.</p>;
  return (
    <div className="space-y-2">
      {withEvidence.map((ref, i) => {
        const evidence = ref.evidence ?? {};
        const commits = strings(evidence.commits);
        const paths = strings(evidence.paths);
        return (
          <div key={i} className="space-y-1 text-sm">
            {typeof evidence.repo === "string" && (
              <p className="text-xs">
                Repo <span className="font-mono">{evidence.repo}</span>
              </p>
            )}
            {commits.length > 0 && (
              <div>
                <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Commits</div>
                <ul className="font-mono text-xs">
                  {commits.map((line, j) => (
                    <li key={j}>{line}</li>
                  ))}
                </ul>
              </div>
            )}
            {paths.length > 0 && (
              <div>
                <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Files</div>
                <ul className="font-mono text-xs">
                  {paths.map((path, j) => (
                    <li key={j}>{path}</li>
                  ))}
                </ul>
              </div>
            )}
            {typeof evidence.quote === "string" && (
              <blockquote className="border-l-4 border-blue-300 dark:border-blue-800 bg-blue-50 dark:bg-blue-950/50 p-2 text-xs italic">
                “{evidence.quote}”
              </blockquote>
            )}
            {typeof evidence.checked === "string" && (
              <p className="text-xs">Checked {evidence.checked}</p>
            )}
            {typeof evidence.as_of === "string" && (
              <p className="text-xs text-slate-500 dark:text-slate-400">As of {evidence.as_of}</p>
            )}
          </div>
        );
      })}
    </div>
  );
}

/**
 * One run's tool-call trace, in call order. The rows are saved even when the run fails.
 * `embedded` drops the panel border so the trace can sit inside a card.
 */
function RunTrace({
  runId,
  title,
  embedded = false,
}: {
  runId: number;
  title: string;
  embedded?: boolean;
}) {
  const [calls, setCalls] = useState<ToolCall[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  // A finished run's trace never changes, so it loads once. Mount with key={runId}.
  useEffect(() => {
    let cancelled = false;
    api.runToolCalls(runId).then(
      (result) => !cancelled && setCalls(result),
      (e) => !cancelled && setError(String(e)),
    );
    return () => {
      cancelled = true;
    };
  }, [runId]);

  return (
    <section className={embedded ? undefined : panel}>
      <h2 className="mb-2 text-sm font-medium">{title}</h2>
      {error ? (
        <p className="text-sm text-red-700 dark:text-red-300">Could not load tool calls: {error}</p>
      ) : calls === null ? (
        <p className={muted}>Loading tool calls…</p>
      ) : calls.length === 0 ? (
        <p className={muted}>This run made no tool calls.</p>
      ) : (
        <ol className="space-y-1">
          {calls.map((call) => (
            <li key={call.id} className="rounded bg-slate-50 dark:bg-slate-800 p-2 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-slate-500 dark:text-slate-400">#{call.step}</span>
                <span className="font-mono font-medium">{call.name}</span>
                <span className="font-mono text-slate-500 dark:text-slate-400">
                  {JSON.stringify(call.args)}
                </span>
                <span
                  className={`ml-auto rounded-full px-2 py-0.5 ${callStatusStyles[call.status] ?? grayBadge}`}
                >
                  {call.status}
                </span>
              </div>
              {call.result_preview && (
                <pre className="mt-1 max-h-32 overflow-auto whitespace-pre-wrap text-slate-600 dark:text-slate-300">
                  {call.result_preview}
                </pre>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

function AssignmentCard({ item, runId }: { item: OutputItem; runId: number }) {
  const [open, setOpen] = useState(false);
  const detailsId = useId();
  const { payload } = item;
  const state = typeof payload.state === "string" ? payload.state : "";
  const dueDate = dueDateOf(payload);
  return (
    <section className={panel}>
      <header className="flex flex-wrap items-center gap-2">
        <h2 className="font-semibold">{String(payload.label ?? "")}</h2>
        <span className={`rounded-full px-2 py-0.5 text-xs ${stateStyles[state] ?? grayBadge}`}>
          {stateLabels[state] ?? (state || "unknown")}
        </span>
        {dueDate && <span className={`ml-auto ${muted}`}>Due {formatDate(dueDate)}</span>}
      </header>
      <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{String(payload.detail ?? "")}</p>
      <button
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        aria-controls={detailsId}
        className="mt-2 text-xs text-blue-600 dark:text-blue-400 hover:underline"
      >
        {open ? "Hide details" : "Show details"}
      </button>
      {open && (
        <div id={detailsId} className="mt-3 space-y-4 border-t border-slate-100 dark:border-slate-800 pt-3">
          <div>
            <h3 className="mb-1 text-sm font-medium">Evidence</h3>
            <Evidence refs={payload.source_refs} />
          </div>
          <div>
            <h3 className="text-sm font-medium">Sources</h3>
            <SourceRefs refs={payload.source_refs} />
          </div>
          <div>
            {/* Mounts only while open, so the trace loads on first expand. */}
            <RunTrace key={runId} runId={runId} title={`Tool calls for run #${runId}`} embedded />
            <p className="mt-1 text-xs text-slate-400 dark:text-slate-500">
              One run checks every assignment, so this trace covers all of them.
            </p>
          </div>
        </div>
      )}
    </section>
  );
}

const errorBox =
  "rounded border border-red-200 dark:border-red-900 bg-red-50 dark:bg-red-950/40 p-3 text-sm text-red-700 dark:text-red-300";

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
      const found = agents.find((a) => a.manifest.agent_id === AGENT_ID) ?? null;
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
    const timer = setInterval(refresh, 5000);
    return () => clearInterval(timer);
  }, [refresh]);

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
  const failedRun = latest?.status === "failed" && latest.id !== output?.run?.id ? latest : null;
  const shownRun = output?.run ?? null;
  const items = output?.items ?? [];
  const dropped = output?.run?.verification_summary?.items_dropped ?? 0;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">Assignment Tracker</h1>
          <p className={muted}>
            Progress on upcoming assignments, read from your project repo through the agent's tools.
          </p>
        </div>
        {agent && (
          <button
            onClick={checkNow}
            disabled={submitting}
            title="Forces a fresh run, bypassing the cache"
            className="shrink-0 rounded bg-blue-600 px-3 py-1.5 text-sm text-white hover:bg-blue-700 disabled:opacity-60"
          >
            {submitting ? "Starting…" : "Check now"}
          </button>
        )}
      </div>

      {loadError && <div className={errorBox}>{loadError}</div>}
      {checkError && <div className={errorBox}>Check now failed: {checkError}</div>}

      {agent === undefined && !loadError && <p className={muted}>Loading…</p>}

      {agent === null && (
        <p className={muted}>
          The Repo Progress agent ({AGENT_ID}) is not registered, so there is nothing to track.
        </p>
      )}

      {agent && (
        <>
          {agent.stale && (
            <p className="rounded bg-amber-50 dark:bg-amber-950/40 p-2 text-xs text-amber-800 dark:text-amber-300">
              Inputs changed since the last run. Press Check now to refresh the cards.
            </p>
          )}

          <p aria-live="polite" className={muted}>
            {inProgress && `Run #${latest.id} is ${latest.status}. Cards update when it finishes.`}
          </p>

          {failedRun && (
            <div className={errorBox}>
              The latest run (#{failedRun.id}) failed: {failedRun.error ?? "no error message"}
              {output?.run && " The cards below come from an earlier run."}
            </div>
          )}

          {!shownRun ? (
            <p className={muted}>
              No output yet. Add your project repo on the Resources page, tag it project-code, and press
              Check now.
            </p>
          ) : items.length === 0 ? (
            <p className={muted}>
              No assignments to show. A card appears only for an assignment due between the past week
              and the next 30 days, with proof from the repo.
            </p>
          ) : (
            <div className="space-y-4">
              {items.map((item) => (
                <AssignmentCard key={item.id} item={item} runId={shownRun.id} />
              ))}
            </div>
          )}

          {dropped > 0 && (
            <p className="rounded bg-amber-50 dark:bg-amber-950/40 p-2 text-xs text-amber-800 dark:text-amber-300">
              {dropped} of {output?.run?.verification_summary?.items_total} cards failed grounding
              verification and were omitted.
            </p>
          )}

          {output?.run && (
            <p className="text-xs text-slate-400 dark:text-slate-500">
              Showing run #{output.run.id}
              {output.run.finished_at && `, finished ${new Date(output.run.finished_at).toLocaleString()}`}.
            </p>
          )}

          {failedRun && (
            <RunTrace
              key={failedRun.id}
              runId={failedRun.id}
              title={`Tool calls for failed run #${failedRun.id}`}
            />
          )}
          {output?.run && items.length === 0 && (
            <RunTrace
              key={output.run.id}
              runId={output.run.id}
              title={`Tool calls for run #${output.run.id}`}
            />
          )}
        </>
      )}
    </div>
  );
}
