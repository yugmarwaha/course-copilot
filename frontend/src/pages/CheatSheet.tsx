import { useEffect, useMemo, useState, type FormEvent } from "react";
import { api, errorDetail, type AgentOutput } from "../lib/api";
import {
  LINES_PER_PAGE,
  entriesFromItems,
  entryLines,
  examFromItems,
  loadPins,
  pinnedEntries,
  reorderPinned,
  savePins,
  sheetLines,
  sheetText,
  storageKey,
  type Entry,
} from "../lib/cheatSheet";
import { SourceRefs } from "../archetypes/SourceRefs";

const AGENT_ID = "cheat_sheet_agent";
const POLL_MS = 2000;

type Stage = { name: "loading" } | { name: "ask" } | { name: "waiting"; runId: number } | { name: "sheet" };

const card = "rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900";
const primaryButton =
  "rounded-md bg-slate-900 px-4 py-2 text-sm text-white hover:bg-slate-700 disabled:opacity-50 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200";
const secondaryButton =
  "rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:hover:bg-slate-800";
const smallButton =
  "rounded border border-slate-300 px-2 py-0.5 text-xs hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:hover:bg-slate-800";

const kindStyle: Record<string, string> = {
  definition: "bg-blue-100 text-blue-800 dark:bg-blue-900/50 dark:text-blue-300",
  formula: "bg-violet-100 text-violet-800 dark:bg-violet-900/50 dark:text-violet-300",
  fact: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
};

export function CheatSheet() {
  const [stage, setStage] = useState<Stage>({ name: "loading" });
  const [result, setResult] = useState<AgentOutput>({ run: null, items: [] });
  const [text, setText] = useState("");
  const [runStatus, setRunStatus] = useState("queued");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [pinned, setPinned] = useState<string[]>([]);
  const [dragIndex, setDragIndex] = useState<number | null>(null);
  const [note, setNote] = useState("");

  const entries = useMemo(() => entriesFromItems(result.items), [result.items]);
  const exam = useMemo(() => examFromItems(result.items), [result.items]);
  const pinKey = storageKey(exam);
  const sheet = pinnedEntries(entries, pinned);
  const candidates = entries.filter((e) => !pinned.includes(e.key));
  const used = sheetLines(sheet);

  // On arrival, show the latest sheet if there is one.
  useEffect(() => {
    let cancelled = false;
    api
      .agentOutput(AGENT_ID)
      .then((output) => {
        if (cancelled) return;
        if (output.items.length > 0) {
          setResult(output);
          setStage({ name: "sheet" });
        } else {
          setStage({ name: "ask" });
        }
      })
      .catch((e) => {
        if (cancelled) return;
        setError(errorDetail(e));
        setStage({ name: "ask" });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // The pins belong to one exam, so load them when the exam changes.
  useEffect(() => {
    setPinned(loadPins(pinKey));
  }, [pinKey]);

  // While waiting, poll the run, then load the agent's output.
  const waitingRunId = stage.name === "waiting" ? stage.runId : null;
  useEffect(() => {
    if (waitingRunId === null) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function check(runId: number) {
      try {
        const run = await api.run(runId);
        if (cancelled) return;
        if (run.status === "failed") {
          setError(run.error ?? "The cheat sheet run failed.");
          setStage({ name: "ask" });
          return;
        }
        if (run.status === "succeeded") {
          const output = await api.agentOutput(AGENT_ID);
          if (cancelled) return;
          if (output.items.length === 0) {
            const dropped = output.run?.verification_summary?.items_dropped ?? 0;
            setError(`No entry passed verification (${dropped} dropped). Try another exam.`);
            setStage({ name: "ask" });
          } else {
            setResult(output);
            setStage({ name: "sheet" });
          }
          return;
        }
        setRunStatus(run.status);
      } catch (e) {
        if (cancelled) return;
        setError(errorDetail(e));
        setStage({ name: "ask" });
        return;
      }
      timer = setTimeout(() => check(runId), POLL_MS);
    }

    check(waitingRunId);
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [waitingRunId]);

  function updatePins(next: string[]) {
    setPinned(next);
    savePins(pinKey, next);
  }

  async function makeSheet(event: FormEvent) {
    event.preventDefault();
    const request = text.trim();
    if (!request) return;
    setError(null);
    setBusy(true);
    try {
      const run = await api.triggerRun(AGENT_ID, { text: request });
      setRunStatus(run.status);
      setStage({ name: "waiting", runId: run.id });
    } catch (e) {
      setError(errorDetail(e));
    } finally {
      setBusy(false);
    }
  }

  async function copySheet() {
    try {
      await navigator.clipboard.writeText(sheetText(sheet));
      setNote("Copied to the clipboard.");
    } catch {
      setNote("Copy failed. Select the text and copy it by hand.");
    }
    setTimeout(() => setNote(""), 3000);
  }

  const summary = result.run?.verification_summary;
  const over = used - LINES_PER_PAGE;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold print:hidden">Exam cheat sheet</h1>
      {error && (
        <div
          role="alert"
          className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700 print:hidden dark:border-red-900 dark:bg-red-950/50 dark:text-red-300"
        >
          {error}
        </div>
      )}

      {stage.name === "loading" && <p className="text-sm text-slate-500">Loading…</p>}

      {(stage.name === "ask" || stage.name === "sheet") && (
        <form onSubmit={makeSheet} className={`${card} space-y-3 print:hidden`}>
          <label htmlFor="exam-request" className="block text-sm font-medium">
            {stage.name === "sheet" ? "Make a sheet for another exam" : "Which exam is the cheat sheet for?"}
          </label>
          <input
            id="exam-request"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Cheat sheet for midterm 1"
            className="w-full rounded-md border border-slate-300 bg-white p-2 text-sm dark:border-slate-700 dark:bg-slate-950"
          />
          <p className="text-xs text-slate-500 dark:text-slate-400">
            The exam must be on the course timeline. The sheet uses your slides, readings and notes dated on or
            before it, and every entry cites its source.
          </p>
          <button type="submit" className={primaryButton} disabled={busy || !text.trim()}>
            {busy ? "Starting…" : "Make cheat sheet"}
          </button>
        </form>
      )}

      {stage.name === "waiting" && (
        <div className={`${card} print:hidden`} role="status" aria-live="polite">
          <p className="font-medium">Building your cheat sheet…</p>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Run is {runStatus}. The agent finds the exam, picks the key terms, and checks each one against its
            source. This can take a minute.
          </p>
          <button className={`${secondaryButton} mt-3`} onClick={() => setStage({ name: "ask" })}>
            Cancel
          </button>
        </div>
      )}

      {stage.name === "sheet" && (
        <>
          <div className={`${card} print:hidden`}>
            <p className="font-medium">
              {exam ? `${exam.title} (${exam.date})` : "Cheat sheet"}
            </p>
            {exam && (
              <p className="text-sm text-slate-500 dark:text-slate-400">
                Used {exam.items_used} slides, readings and notes dated on or before the exam
                {exam.undated_items > 0
                  ? `, ${exam.undated_items} of them with no date (those may come from after the exam).`
                  : "."}
              </p>
            )}
          </div>

          {summary && summary.items_dropped > 0 && (
            <div className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800 print:hidden dark:border-amber-900 dark:bg-amber-950/50 dark:text-amber-300">
              <p className="font-medium">
                {entries.length} of {summary.items_total} entries could be verified.
              </p>
              <p>The rest were left out because their source did not support them.</p>
              {summary.notes.length > 0 && (
                <ul className="mt-1 list-disc pl-5">
                  {summary.notes.map((n, i) => (
                    <li key={i}>{n}</li>
                  ))}
                </ul>
              )}
            </div>
          )}

          <div className="grid gap-6 lg:grid-cols-2">
            <section aria-labelledby="candidates" className="space-y-2 print:hidden">
              <h2 id="candidates" className="text-lg font-semibold">
                Candidates ({candidates.length})
              </h2>
              {candidates.length === 0 && (
                <p className="text-sm text-slate-500 dark:text-slate-400">Every entry is on your sheet.</p>
              )}
              <ul className="space-y-2">
                {candidates.map((entry) => (
                  <li key={entry.key} className={card}>
                    <EntryBody entry={entry} />
                    <button
                      className={`${smallButton} mt-2`}
                      onClick={() => updatePins([...pinned, entry.key])}
                      aria-label={`Pin ${entry.heading}`}
                    >
                      Pin to sheet
                    </button>
                  </li>
                ))}
              </ul>
            </section>

            <section aria-labelledby="sheet" className="space-y-3 print:col-span-2">
              <div className="flex flex-wrap items-center gap-2 print:hidden">
                <h2 id="sheet" className="mr-auto text-lg font-semibold">
                  Your sheet ({sheet.length})
                </h2>
                <button className={secondaryButton} onClick={copySheet} disabled={sheet.length === 0}>
                  Copy
                </button>
                <button className={secondaryButton} onClick={() => window.print()} disabled={sheet.length === 0}>
                  Print
                </button>
              </div>
              <div aria-live="polite" className="h-4 text-xs text-slate-500 print:hidden">
                {note}
              </div>

              <div className="print:hidden">
                <div className="mb-1 flex justify-between text-xs">
                  <span>
                    {used} / {LINES_PER_PAGE} lines
                  </span>
                  <span className={over > 0 ? "font-medium text-red-600 dark:text-red-400" : "text-slate-500"}>
                    {over > 0 ? `Over by ${over} lines. Unpin something to fit one page.` : "Fits one page"}
                  </span>
                </div>
                <div
                  role="meter"
                  aria-label="Cheat sheet size"
                  aria-valuemin={0}
                  aria-valuemax={LINES_PER_PAGE}
                  aria-valuenow={Math.min(used, LINES_PER_PAGE)}
                  className="h-2 overflow-hidden rounded bg-slate-200 dark:bg-slate-800"
                >
                  <div
                    className={`h-full ${over > 0 ? "bg-red-500" : "bg-emerald-500"}`}
                    style={{ width: `${Math.min(100, (used / LINES_PER_PAGE) * 100)}%` }}
                  />
                </div>
              </div>

              {sheet.length === 0 && (
                <p className="text-sm text-slate-500 dark:text-slate-400 print:hidden">
                  Pin entries from the list to build your sheet. Drag them, or use the arrows, to put them in
                  order.
                </p>
              )}
              <ol className="space-y-2 print:space-y-1 print:text-black">
                {sheet.map((entry, i) => (
                  <li
                    key={entry.key}
                    draggable
                    onDragStart={() => setDragIndex(i)}
                    onDragOver={(e) => e.preventDefault()}
                    onDrop={() => {
                      if (dragIndex !== null) updatePins(reorderPinned(pinned, sheet, dragIndex, i));
                      setDragIndex(null);
                    }}
                    onDragEnd={() => setDragIndex(null)}
                    className={`${card} print:border-0 print:bg-white print:p-0 ${dragIndex === i ? "opacity-50" : ""}`}
                  >
                    <EntryBody entry={entry} />
                    <div className="mt-2 flex gap-1 print:hidden">
                      <button
                        className={smallButton}
                        disabled={i === 0}
                        onClick={() => updatePins(reorderPinned(pinned, sheet, i, i - 1))}
                        aria-label={`Move ${entry.heading} up`}
                      >
                        Up
                      </button>
                      <button
                        className={smallButton}
                        disabled={i === sheet.length - 1}
                        onClick={() => updatePins(reorderPinned(pinned, sheet, i, i + 1))}
                        aria-label={`Move ${entry.heading} down`}
                      >
                        Down
                      </button>
                      <button
                        className={smallButton}
                        onClick={() => updatePins(pinned.filter((k) => k !== entry.key))}
                        aria-label={`Unpin ${entry.heading}`}
                      >
                        Unpin
                      </button>
                      <span className="ml-auto text-xs text-slate-400">
                        {entryLines(entry)} {entryLines(entry) === 1 ? "line" : "lines"}
                      </span>
                    </div>
                  </li>
                ))}
              </ol>
            </section>
          </div>
        </>
      )}
    </div>
  );
}

function EntryBody({ entry }: { entry: Entry }) {
  return (
    <div>
      <div className="flex items-start gap-2">
        <span className="font-medium">{entry.heading}</span>
        <span className={`rounded px-1.5 py-0.5 text-xs print:hidden ${kindStyle[entry.kind] ?? kindStyle.fact}`}>
          {entry.kind}
        </span>
      </div>
      <p className="text-sm text-slate-700 dark:text-slate-300 print:text-black">{entry.body}</p>
      <div className="print:hidden">
        <SourceRefs refs={entry.refs} />
      </div>
    </div>
  );
}
