import {
  ArrowDown,
  ArrowUp,
  Check,
  Copy,
  FileText,
  GripVertical,
  Pin,
  Printer,
  X,
} from "lucide-react";
import { Notice } from "./Study";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { courseId, api, errorDetail, type AgentOutput } from "../lib/api";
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
} from "../lib/cheatSheet";
import { SourceRefs } from "../archetypes/SourceRefs";

const AGENT_ID = "cheat_sheet_agent";
const POLL_MS = 2000;

type Stage =
  | { name: "loading" }
  | { name: "ask" }
  | { name: "waiting"; runId: number }
  | { name: "sheet" };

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
  const pinKey =
    (courseId === 1 ? "" : `course:${courseId}:`) + storageKey(exam);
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
            const dropped =
              output.run?.verification_summary?.items_dropped ?? 0;
            setError(
              `No entry passed verification (${dropped} dropped). Try another exam.`,
            );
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
      setNote("Clipboard unavailable. Try printing to PDF.");
    }
    setTimeout(() => setNote(""), 3000);
  }

  const summary = result.run?.verification_summary;
  const over = used - LINES_PER_PAGE;

  function move(from: number, to: number) {
    updatePins(reorderPinned(pinned, sheet, from, to));
  }
  return (
    <div className="stack">
      <h1 className="print:hidden">Cheat sheet</h1>
      <Notice text={error || ""} />
      {stage.name === "loading" && <p role="status">Opening sheet…</p>}
      {stage.name === "waiting" ? (
        <div className="panel face" role="status">
          <FileText />
          <h2>Preparing exam material</h2>
          <small>
            {runStatus === "verifying"
              ? "Checking source excerpts…"
              : "Collecting notes and readings…"}
          </small>
          <button
            className="secondary"
            onClick={() =>
              setStage(entries.length ? { name: "sheet" } : { name: "ask" })
            }
          >
            Stop waiting
          </button>
        </div>
      ) : (
        <>
          <form onSubmit={makeSheet} className="panel stack print:hidden">
            <h2>Choose an exam</h2>
            <div className="row">
              <input
                className="field grow basis-48"
                aria-label="Exam name"
                placeholder="e.g. Midterm 1"
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
              <button className="primary" disabled={busy || !text.trim()}>
                Generate entries
              </button>
            </div>
            <small>
              Use an exam on your course timeline. Copilot checks slides,
              readings and notes up to the exam date, including undated
              material.
            </small>
          </form>
          <div className="folio">
            <section className="panel print:hidden stack">
              <div className="between">
                <h2>Source entries</h2>
                <small>{candidates.length} available</small>
              </div>
              {summary?.items_dropped ? (
                <small>
                  {summary.items_dropped} unverified entries omitted
                </small>
              ) : null}
              {!candidates.length && (
                <p className="muted">
                  {entries.length
                    ? "All entries pinned."
                    : "Verified entries will appear here. Pin the ones you need, then arrange them on your page."}
                </p>
              )}
              {candidates.map((e) => (
                <article className="entry" key={e.key}>
                  <div className="between">
                    <span className="eyebrow">
                      {e.kind} · {entryLines(e)} lines
                    </span>
                    <button
                      className="textlink"
                      onClick={() => updatePins([...pinned, e.key])}
                    >
                      <Pin />
                      Pin
                    </button>
                  </div>
                  <strong>{e.heading}</strong>
                  <p>{e.body}</p>
                  <SourceRefs refs={e.refs} />
                </article>
              ))}
            </section>
            <div className="stack sheet-preview">
              <div className="print:hidden">
                <div className="between">
                  <h2>Your page</h2>
                  <small className={over > 0 ? "late" : ""}>
                    {over > 0
                      ? over + " lines over"
                      : used + " / " + LINES_PER_PAGE + " estimated lines"}
                  </small>
                </div>
                <progress value={used} max={LINES_PER_PAGE} />
              </div>
              <article className="paper">
                <header>
                  <h2 className="display">{exam?.title || "Exam notes"}</h2>
                  {exam && (
                    <small>
                      {exam.date} · {exam.items_used} sources ·{" "}
                      {exam.undated_items} undated
                    </small>
                  )}
                </header>
                {!sheet.length && (
                  <div className="quiet">
                    <Pin />
                    <strong>No pinned entries</strong>
                    <small>Pin a source entry to add it here.</small>
                  </div>
                )}
                {sheet.map((e, i) => (
                  <div
                    className="paperline"
                    key={e.key}
                    draggable
                    onDragStart={() => setDragIndex(i)}
                    onDragEnd={() => setDragIndex(null)}
                    onDragOver={(ev) => ev.preventDefault()}
                    onDrop={() => {
                      if (dragIndex !== null) move(dragIndex, i);
                      setDragIndex(null);
                    }}
                  >
                    <GripVertical className="print:hidden" size={15} />
                    <div className="grow">
                      <strong>{e.heading}</strong> {e.body}
                      <div className="print:hidden">
                        <SourceRefs refs={e.refs} />
                      </div>
                    </div>
                    <div className="print:hidden controls">
                      <button
                        className="icon"
                        aria-label="Move up"
                        disabled={!i}
                        onClick={() => move(i, i - 1)}
                      >
                        <ArrowUp />
                      </button>
                      <button
                        className="icon"
                        aria-label="Move down"
                        disabled={i === sheet.length - 1}
                        onClick={() => move(i, i + 1)}
                      >
                        <ArrowDown />
                      </button>
                      <button
                        className="icon"
                        aria-label="Unpin"
                        onClick={() =>
                          updatePins(pinned.filter((k) => k !== e.key))
                        }
                      >
                        <X />
                      </button>
                    </div>
                  </div>
                ))}
              </article>
              <div className="row print:hidden">
                <button
                  className="secondary"
                  disabled={!sheet.length}
                  onClick={copySheet}
                >
                  <Copy />
                  Copy
                </button>
                <button
                  className="primary"
                  disabled={!sheet.length}
                  onClick={() => window.print()}
                >
                  <Printer />
                  Print
                </button>
                {note && (
                  <span className="row" role="status">
                    <Check size={16} />
                    {note}
                  </span>
                )}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
