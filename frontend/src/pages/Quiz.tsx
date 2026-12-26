import {
  ArrowLeft,
  ArrowRight,
  Check,
  ChevronRight,
  Layers,
  ListChecks,
} from "lucide-react";
import { send, today } from "../lib/study";
import { Notice } from "./Study";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  api,
  errorDetail,
  type QuizAttempt,
  type QuizAttemptSummary,
  type QuizReview,
  type QuizReviewQuestion,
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

export function Quiz() {
  const [stage, setStage] = useState<Stage>({ name: "ask" });
  const [format, setFormat] = useState("multiple choice");
  const [count, setCount] = useState(5);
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
    const request = `Create ${count} ${format} questions on ${text.trim() || "all course material"}`;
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
        setStage({
          name: "taking",
          attempt: await api.quizAttempt(summary.id),
        });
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
        attempt.questions.map((q) => ({
          question_id: q.id,
          answer_index: answers[q.id] ?? null,
        })),
      );
      setStage({ name: "review", review });
    } catch (e) {
      setError(errorDetail(e));
    } finally {
      setBusy(false);
    }
  }

  const exit = () => {
    setError(null);
    setStage({ name: "ask" });
  };
  return (
    <div className="stack">
      <div className="between">
        <h1>Quizzes</h1>
        {stage.name !== "ask" && (
          <button className="secondary" onClick={exit}>
            <ArrowLeft />
            All quizzes
          </button>
        )}
      </div>
      <Notice text={error || ""} />
      {stage.name === "ask" && (
        <div className="split">
          <form className="panel stack" onSubmit={makeQuiz}>
            <h2>What would you like to review?</h2>
            <textarea
              rows={4}
              aria-label="Quiz topic"
              className="field"
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="A topic, unit or lecture. Leave blank for the full course."
            />
            <fieldset>
              <legend>Question style</legend>
              <div className="segments">
                {["multiple choice", "true/false"].map((f, i) => (
                  <button
                    type="button"
                    key={f}
                    aria-pressed={format === f}
                    onClick={() => setFormat(f)}
                  >
                    {i ? "True or false" : "Multiple choice"}
                  </button>
                ))}
              </div>
            </fieldset>
            <label>
              <span className="between">
                Questions <span className="badge">{count}</span>
              </span>
              <input
                type="range"
                aria-label="Questions"
                min={1}
                max={25}
                value={count}
                onChange={(e) => setCount(+e.target.value)}
                className="w-full mt-3"
              />
            </label>
            <div className="between">
              <small>Only questions supported by your sources appear.</small>
              <button className="primary" disabled={busy}>
                Create quiz <ArrowRight />
              </button>
            </div>
          </form>
          <section className="panel">
            <h2>Past attempts</h2>
            {!history.length && (
              <div className="quiet">
                <ListChecks />
                <strong>No attempts yet</strong>
                <small>Resume a quiz or review your results here.</small>
              </div>
            )}
            {history.map((a) => (
              <button
                className="tool w-full text-left"
                key={a.id}
                onClick={() => openAttempt(a)}
              >
                <span className="grow">
                  <strong>{a.scope || a.raw_request}</strong>
                  <small>
                    {new Date(a.created_at).toLocaleDateString()} · {a.total}{" "}
                    questions
                  </small>
                </span>
                <span className="badge">
                  {a.completed_at ? a.score + " / " + a.total : "Resume"}
                </span>
                <ChevronRight />
              </button>
            ))}
          </section>
        </div>
      )}
      {stage.name === "waiting" && (
        <section className="panel face" role="status">
          <ListChecks />
          <h2>Preparing your quiz</h2>
          <p>
            {runStatus === "verifying"
              ? "Checking every answer against your course materials."
              : runStatus === "queued"
                ? "Waiting for the study worker…"
                : "Writing questions from your materials…"}
          </p>
        </section>
      )}
      {stage.name === "taking" && (
        <Take
          attempt={stage.attempt}
          answers={answers}
          pick={(id, n) => setAnswers({ ...answers, [id]: n })}
          finish={() => submit(stage.attempt)}
          busy={busy}
        />
      )}
      {stage.name === "review" && <Review result={stage.review} />}
    </div>
  );
}

function Disclosure({ attempt }: { attempt: QuizAttempt | QuizReview }) {
  return (
    <>
      {attempt.count_note && <small>{attempt.count_note}</small>}
      {attempt.shortfall > 0 && (
        <details className="notice">
          <summary>
            {attempt.verified_count} of {attempt.requested_count} questions
            passed verification
          </summary>
          {attempt.dropped_notes.map((n, i) => (
            <p key={i}>{n}</p>
          ))}
        </details>
      )}
    </>
  );
}

function Take({
  attempt,
  answers,
  pick,
  finish,
  busy,
}: {
  attempt: QuizAttempt;
  answers: Record<number, number>;
  pick: (id: number, n: number) => void;
  finish: () => void;
  busy: boolean;
}) {
  const [index, setIndex] = useState(0);
  const q = attempt.questions[index];
  const left = attempt.total - Object.keys(answers).length;
  return (
    <div className="reading stack">
      <Disclosure attempt={attempt} />
      <section className="panel stack">
        <div className="between">
          <strong>
            Question {index + 1} of {attempt.total}
          </strong>
          <small>{left} unanswered</small>
        </div>
        <div className="steps">
          {attempt.questions.map((item, i) => (
            <button
              key={item.id}
              title={"Question " + (i + 1)}
              aria-current={index === i}
              className={answers[item.id] !== undefined ? "filled" : ""}
              onClick={() => setIndex(i)}
            >
              {i + 1}
            </button>
          ))}
        </div>
        <small>{q.topic}</small>
        <h2 className="display">{q.question}</h2>
        <div className="choices">
          {q.choices.map((c, i) => (
            <button
              key={i}
              aria-pressed={answers[q.id] === i}
              onClick={() => pick(q.id, i)}
            >
              <b>{letter(i)}</b>
              {c}
              {answers[q.id] === i && <Check />}
            </button>
          ))}
        </div>
        <div className="between">
          <button
            className="secondary"
            disabled={!index}
            onClick={() => setIndex(index - 1)}
          >
            <ArrowLeft />
            Previous
          </button>
          {index + 1 < attempt.total ? (
            <button className="primary" onClick={() => setIndex(index + 1)}>
              Next
              <ArrowRight />
            </button>
          ) : (
            <button
              className="primary"
              disabled={busy}
              onClick={() => {
                if (!left || confirm("Submit with " + left + " unanswered?"))
                  finish();
              }}
            >
              Submit quiz
            </button>
          )}
        </div>
      </section>
    </div>
  );
}

function Review({ result }: { result: QuizReview }) {
  const [wrong, setWrong] = useState(false);
  return (
    <div className="reading stack">
      <div className="panel stack">
        <div className="eyebrow">Quiz results</div>
        <h2 className="display">
          {result.score} of {result.total} correct
        </h2>
        <progress value={result.score || 0} max={result.total} />
        <small>{result.raw_request}</small>
        <Disclosure attempt={result} />
        <div className="segments">
          <button aria-pressed={!wrong} onClick={() => setWrong(false)}>
            All answers
          </button>
          <button aria-pressed={wrong} onClick={() => setWrong(true)}>
            Missed · {result.total - (result.score || 0)}
          </button>
        </div>
      </div>
      {result.questions.map((q, i) =>
        wrong && q.is_correct ? null : (
          <ReviewQuestion key={q.id} q={q} number={i + 1} />
        ),
      )}
      {wrong && result.score === result.total && (
        <p>Every answer was correct.</p>
      )}
    </div>
  );
}
function ReviewQuestion({
  q,
  number,
}: {
  q: QuizReviewQuestion;
  number: number;
}) {
  const [status, setStatus] = useState("");
  async function save() {
    setStatus("Saving…");
    try {
      await send("cards", {
        front: q.question,
        back: q.choices[q.correct_index],
        today: today(),
      });
      setStatus("Added to flashcards");
    } catch {
      setStatus("Try again");
    }
  }
  return (
    <section className="panel stack">
      <div className="between">
        <small>{q.topic}</small>
        <span className="badge" data-state={q.is_correct ? "ready" : "behind"}>
          {q.is_correct
            ? "Correct"
            : q.student_answer_index === null
              ? "Skipped"
              : "Incorrect"}
        </span>
      </div>
      <h2>
        {number}. {q.question}
      </h2>
      <ol className="choices">
        {q.choices.map((c, i) => (
          <li
            key={i}
            data-state={
              q.correct_index === i
                ? "right"
                : q.student_answer_index === i
                  ? "wrong"
                  : ""
            }
          >
            <b>{letter(i)}</b>
            {c}
            {q.correct_index === i && <small>Correct</small>}
            {q.student_answer_index === i && <small>Your choice</small>}
          </li>
        ))}
      </ol>
      <div className="between">
        <SourceRefs
          refs={q.source_refs.map((s) => ({
            ...s,
            excerpt: s.excerpt || undefined,
          }))}
        />
        <button
          className="textlink"
          disabled={!!status && status !== "Try again"}
          onClick={save}
        >
          <Layers />
          {status || "Save as flashcard"}
        </button>
      </div>
    </section>
  );
}
