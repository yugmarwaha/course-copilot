import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  api,
  errorDetail,
  type QuizAttempt,
  type QuizAttemptSummary,
  type QuizReview,
  type QuizReviewQuestion,
  type SourceRef,
} from "../lib/api";
import { SourceRefs } from "../archetypes/SourceRefs";

// One page, four stages: ask for a quiz in free text, wait for the agent,
// take the quiz, then review the scored attempt. The server holds the right
// answers until the attempt is submitted.
type Stage =
  | { name: "ask" }
  | { name: "waiting"; runId: number }
  | { name: "taking"; attempt: QuizAttempt }
  | { name: "review"; review: QuizReview };

const POLL_MS = 2000;

function letter(index: number): string {
  return String.fromCharCode(65 + index);
}

const card = "rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900";
const primaryButton =
  "rounded-md bg-slate-900 px-4 py-2 text-sm text-white hover:bg-slate-700 disabled:opacity-50 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200";
const secondaryButton =
  "rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800";

export function Quiz() {
  const [stage, setStage] = useState<Stage>({ name: "ask" });
  const [text, setText] = useState("");
  const [runStatus, setRunStatus] = useState("queued");
  const [answers, setAnswers] = useState<Record<number, number>>({});
  const [history, setHistory] = useState<QuizAttemptSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refreshHistory = useCallback(async () => {
    try {
      setHistory(await api.quizAttempts());
    } catch (e) {
      setError(errorDetail(e));
    }
  }, []);

  useEffect(() => {
    if (stage.name === "ask") refreshHistory();
  }, [stage.name, refreshHistory]);

  // While waiting: poll the run, then start an attempt from its questions.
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
          setError(run.error ?? "The quiz run failed.");
          setStage({ name: "ask" });
          return;
        }
        if (run.status === "succeeded") {
          const attempt = await api.startQuizAttempt(runId);
          if (cancelled) return;
          setAnswers({});
          setStage({ name: "taking", attempt });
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

  async function makeQuiz(event: FormEvent) {
    event.preventDefault();
    const request = text.trim();
    if (!request) return;
    setError(null);
    setBusy(true);
    try {
      const run = await api.triggerRun("quiz_agent", { text: request });
      setRunStatus(run.status);
      setStage({ name: "waiting", runId: run.id });
    } catch (e) {
      setError(errorDetail(e));
    } finally {
      setBusy(false);
    }
  }

  async function openAttempt(summary: QuizAttemptSummary) {
    setError(null);
    try {
      if (summary.completed_at) {
        setStage({ name: "review", review: await api.quizReview(summary.id) });
      } else {
        setAnswers({});
        setStage({ name: "taking", attempt: await api.quizAttempt(summary.id) });
      }
    } catch (e) {
      setError(errorDetail(e));
    }
  }

  async function submit(attempt: QuizAttempt) {
    setError(null);
    setBusy(true);
    try {
      const review = await api.submitQuiz(
        attempt.id,
        attempt.questions.map((q) => ({ question_id: q.id, answer_index: answers[q.id] ?? null })),
      );
      setStage({ name: "review", review });
    } catch (e) {
      setError(errorDetail(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Quiz</h1>
      {error && (
        <div
          role="alert"
          className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/50 dark:text-red-300"
        >
          {error}
        </div>
      )}

      {stage.name === "ask" && (
        <AskStage
          text={text}
          setText={setText}
          busy={busy}
          onSubmit={makeQuiz}
          history={history}
          onOpen={openAttempt}
        />
      )}

      {stage.name === "waiting" && (
        <div className={card} role="status" aria-live="polite">
          <p className="font-medium">Writing your quiz…</p>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Run is {runStatus}. The agent finds the material, writes the questions, and checks each
            one against its source. This can take a minute.
          </p>
          <button className={`${secondaryButton} mt-3`} onClick={() => setStage({ name: "ask" })}>
            Cancel
          </button>
        </div>
      )}

      {stage.name === "taking" && (
        <TakingStage
          attempt={stage.attempt}
          answers={answers}
          setAnswer={(questionId, index) => setAnswers((a) => ({ ...a, [questionId]: index }))}
          busy={busy}
          onSubmit={() => submit(stage.attempt)}
          onLeave={() => setStage({ name: "ask" })}
        />
      )}

      {stage.name === "review" && (
        <ReviewStage review={stage.review} onDone={() => setStage({ name: "ask" })} />
      )}
    </div>
  );
}

function AskStage(props: {
  text: string;
  setText: (value: string) => void;
  busy: boolean;
  onSubmit: (event: FormEvent) => void;
  history: QuizAttemptSummary[];
  onOpen: (summary: QuizAttemptSummary) => void;
}) {
  return (
    <>
      <form onSubmit={props.onSubmit} className={`${card} space-y-3`}>
        <label htmlFor="quiz-request" className="block text-sm font-medium">
          What should the quiz cover?
        </label>
        <textarea
          id="quiz-request"
          value={props.text}
          onChange={(e) => props.setText(e.target.value)}
          rows={3}
          placeholder="Quiz me on all content in unit 1 with 20 multiple choice questions"
          className="w-full rounded-md border border-slate-300 bg-white p-2 text-sm dark:border-slate-700 dark:bg-slate-950"
        />
        <p className="text-xs text-slate-500 dark:text-slate-400">
          Say the topic or unit, how many questions, and the format (multiple choice or true/false).
          Every question cites your course material, and any that cannot be checked are left out.
        </p>
        <button type="submit" className={primaryButton} disabled={props.busy || !props.text.trim()}>
          {props.busy ? "Starting…" : "Make quiz"}
        </button>
      </form>

      <section aria-labelledby="past-quizzes" className="space-y-2">
        <h2 id="past-quizzes" className="text-lg font-semibold">
          Past attempts
        </h2>
        {props.history.length === 0 ? (
          <p className="text-sm text-slate-500 dark:text-slate-400">No attempts yet.</p>
        ) : (
          <ul className="space-y-2">
            {props.history.map((attempt) => (
              <li key={attempt.id}>
                <button
                  onClick={() => props.onOpen(attempt)}
                  className={`${card} flex w-full items-center justify-between gap-4 text-left hover:bg-slate-50 dark:hover:bg-slate-800`}
                >
                  <span className="min-w-0">
                    <span className="block truncate text-sm font-medium">{attempt.raw_request}</span>
                    <span className="text-xs text-slate-500 dark:text-slate-400">
                      {new Date(attempt.created_at).toLocaleString()}
                    </span>
                  </span>
                  <span className="shrink-0 text-sm">
                    {attempt.completed_at ? `${attempt.score} / ${attempt.total}` : "not finished"}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

/** Says so when the student asked for more questions than a quiz allows. */
function CountNote({ attempt }: { attempt: QuizAttempt | QuizReview }) {
  if (!attempt.count_note) return null;
  return (
    <p className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/50 dark:text-amber-300">
      {attempt.count_note}
    </p>
  );
}

/** Says so when the quiz is shorter than asked, and why. Never hides it. */
function Shortfall({ attempt }: { attempt: QuizAttempt | QuizReview }) {
  if (attempt.shortfall <= 0) return null;
  return (
    <div className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/50 dark:text-amber-300">
      <p className="font-medium">
        {attempt.verified_count} of {attempt.requested_count} requested questions could be verified.
      </p>
      <p>
        The rest were left out because their source did not support them. Nothing was added in their
        place.
      </p>
      {attempt.dropped_notes.length > 0 && (
        <ul className="mt-1 list-disc pl-5">
          {attempt.dropped_notes.map((note, i) => (
            <li key={i}>{note}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function TakingStage(props: {
  attempt: QuizAttempt;
  answers: Record<number, number>;
  setAnswer: (questionId: number, index: number) => void;
  busy: boolean;
  onSubmit: () => void;
  onLeave: () => void;
}) {
  const { attempt, answers } = props;
  const answered = attempt.questions.filter((q) => answers[q.id] !== undefined).length;
  const unanswered = attempt.questions.length - answered;

  return (
    <div className="space-y-4">
      <div>
        <p className="font-medium">{attempt.raw_request}</p>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          {attempt.questions.length} questions · {answered} answered
        </p>
      </div>
      <CountNote attempt={attempt} />
      <Shortfall attempt={attempt} />

      <ol className="space-y-4">
        {attempt.questions.map((q, n) => (
          <li key={q.id}>
            <fieldset className={card}>
              <legend className="sr-only">Question {n + 1}</legend>
              <p className="font-medium">
                {n + 1}. {q.question}
              </p>
              {q.topic && <p className="text-xs text-slate-500 dark:text-slate-400">{q.topic}</p>}
              <div className="mt-2 space-y-1">
                {q.choices.map((choice, i) => (
                  <label
                    key={i}
                    className="flex cursor-pointer items-start gap-2 rounded px-2 py-1 text-sm hover:bg-slate-100 dark:hover:bg-slate-800"
                  >
                    <input
                      type="radio"
                      name={`question-${q.id}`}
                      checked={answers[q.id] === i}
                      onChange={() => props.setAnswer(q.id, i)}
                      className="mt-1"
                    />
                    <span>
                      {letter(i)}. {choice}
                    </span>
                  </label>
                ))}
              </div>
            </fieldset>
          </li>
        ))}
      </ol>

      <div className="flex flex-wrap items-center gap-3">
        <button className={primaryButton} disabled={props.busy} onClick={props.onSubmit}>
          {props.busy ? "Scoring…" : "Submit answers"}
        </button>
        <button className={secondaryButton} onClick={props.onLeave}>
          Leave for now
        </button>
        {unanswered > 0 && (
          <span className="text-sm text-slate-500 dark:text-slate-400">
            {unanswered} unanswered, and unanswered questions count as wrong.
          </span>
        )}
      </div>
    </div>
  );
}

function ReviewStage({ review, onDone }: { review: QuizReview; onDone: () => void }) {
  const [onlyWrong, setOnlyWrong] = useState(false);
  const wrong = review.questions.filter((q) => !q.is_correct);
  const shown = onlyWrong ? wrong : review.questions;

  return (
    <div className="space-y-4">
      <div className={card}>
        <p className="text-sm text-slate-500 dark:text-slate-400">{review.raw_request}</p>
        <p className="mt-1 text-2xl font-semibold">
          {review.score} / {review.total} correct
        </p>
      </div>
      <CountNote attempt={review} />
      <Shortfall attempt={review} />

      <div className="flex flex-wrap items-center gap-2">
        <div className="flex gap-1 rounded-lg bg-slate-100 p-1 text-sm dark:bg-slate-800">
          <button
            onClick={() => setOnlyWrong(false)}
            aria-pressed={!onlyWrong}
            className={`rounded-md px-3 py-1 ${!onlyWrong ? "bg-white shadow dark:bg-slate-700" : "text-slate-500 dark:text-slate-400"}`}
          >
            All questions
          </button>
          <button
            onClick={() => setOnlyWrong(true)}
            aria-pressed={onlyWrong}
            className={`rounded-md px-3 py-1 ${onlyWrong ? "bg-white shadow dark:bg-slate-700" : "text-slate-500 dark:text-slate-400"}`}
          >
            Wrong answers ({wrong.length})
          </button>
        </div>
        <button className={`${secondaryButton} ml-auto`} onClick={onDone}>
          New quiz
        </button>
      </div>

      {shown.length === 0 && (
        <p className="text-sm text-slate-500 dark:text-slate-400">Nothing wrong. Well done.</p>
      )}
      <ol className="space-y-4">
        {shown.map((q) => (
          <li key={q.id}>
            <ReviewQuestion q={q} number={review.questions.indexOf(q) + 1} />
          </li>
        ))}
      </ol>
    </div>
  );
}

function ReviewQuestion({ q, number }: { q: QuizReviewQuestion; number: number }) {
  // SourceRefs opens the cited text with the excerpt highlighted.
  const refs: SourceRef[] = q.source_refs.map((s) => ({
    resource_item_id: s.resource_item_id,
    excerpt: s.excerpt ?? undefined,
  }));

  return (
    <div
      className={`${card} ${q.is_correct ? "border-l-4 border-l-emerald-500" : "border-l-4 border-l-red-500"}`}
    >
      <p className="font-medium">
        {number}. {q.question}
      </p>
      <p className="text-xs text-slate-500 dark:text-slate-400">
        {q.is_correct ? "Correct" : q.student_answer_index === null ? "Not answered" : "Wrong"}
        {q.topic ? ` · ${q.topic}` : ""}
      </p>
      <ul className="mt-2 space-y-1">
        {q.choices.map((choice, i) => {
          const isCorrect = i === q.correct_index;
          const isYours = i === q.student_answer_index;
          return (
            <li
              key={i}
              className={`rounded px-2 py-1 text-sm ${
                isCorrect
                  ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/50 dark:text-emerald-300"
                  : isYours
                    ? "bg-red-100 text-red-800 dark:bg-red-900/50 dark:text-red-300"
                    : "text-slate-600 dark:text-slate-300"
              }`}
            >
              {letter(i)}. {choice}
              {isCorrect && <strong className="ml-2">correct answer</strong>}
              {isYours && !isCorrect && <strong className="ml-2">your answer</strong>}
              {isYours && isCorrect && <strong className="ml-2">(your answer)</strong>}
            </li>
          );
        })}
      </ul>
      {q.source_refs.length > 0 && (
        <div className="mt-2 text-xs text-slate-500 dark:text-slate-400">
          Source: {q.source_refs.map((s) => s.title ?? `item ${s.resource_item_id}`).join(", ")}
          <SourceRefs refs={refs} />
        </div>
      )}
    </div>
  );
}
