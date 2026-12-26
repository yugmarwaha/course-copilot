import {
  useCallback,
  useMemo,
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  CalendarPlus,
  GraduationCap,
  Check,
  ChevronRight,
  Download,
  FilePlus2,
  Layers,
  MessageCircle,
  Plus,
  Send,
  Trash2,
} from "lucide-react";
import { SourceRefs } from "../archetypes/SourceRefs";
import { request, errorDetail } from "../lib/api";
import {
  calendar,
  dayText,
  send,
  today,
  useStudy,
  type Card,
  type Task,
  type Turn,
  type Study,
} from "../lib/study";

export function Notice({ text }: { text: string }) {
  return text ? (
    <p role="alert" className="notice">
      {text}
    </p>
  ) : null;
}

export function TaskRow({
  task,
  change,
  remove,
}: {
  task: Task;
  change: () => void;
  remove?: () => void;
}) {
  return (
    <div className="task">
      <button
        className={"tick " + (task.done ? "checked" : "")}
        aria-label={(task.done ? "Reopen " : "Complete ") + task.title}
        aria-pressed={task.done}
        onClick={change}
      >
        {task.done && <Check size={14} />}
      </button>
      <div className="grow min-w-0">
        <p className={task.done ? "line-through muted" : ""}>{task.title}</p>
        <small>
          {task.origin === "canvas"
            ? "Canvas"
            : task.origin === "plan"
              ? "Study session"
              : "Task"}
          {task.minutes > 0 && " · " + task.minutes + " min"}
          {task.due_at &&
            " · " +
              new Date(task.due_at + "Z").toLocaleTimeString([], {
                hour: "numeric",
                minute: "2-digit",
              })}
        </small>
      </div>
      <span
        className={
          task.day && task.day < today() && !task.done ? "late" : "muted"
        }
      >
        {task.day === today()
          ? "Today"
          : task.day
            ? dayText(task.day)
            : "Undated"}
      </span>
      {remove && (
        <button
          className="icon"
          aria-label={"Delete " + task.title}
          onClick={remove}
        >
          <Trash2 />
        </button>
      )}
    </div>
  );
}
export function TaskList({
  study,
  limit,
  assignments = false,
  selected,
}: {
  study: ReturnType<typeof useStudy>;
  limit?: number;
  assignments?: boolean;
  selected?: string;
}) {
  const { act, data } = study;
  if (!data) return null;
  const rows = data.tasks
    .filter((t) => !selected || t.day === selected)
    .filter((t) => (!assignments || t.origin !== "plan") && (!limit || !t.done))
    .slice(0, limit);
  if (!rows.length && selected)
    return <p className="empty">No tasks on {dayText(selected)}.</p>;
  if (!rows.length && assignments && data.deadlines.length) return null;
  return rows.length ? (
    <>
      {rows.map((t) => (
        <TaskRow
          key={t.id}
          task={t}
          change={() =>
            act(() => send("tasks/" + t.id, { done: !t.done }, "PATCH"))
          }
          remove={
            limit
              ? undefined
              : () => {
                  if (confirm("Delete this task?"))
                    act(() => send("tasks/" + t.id, undefined, "DELETE"));
                }
          }
        />
      ))}
    </>
  ) : (
    <p className="empty">
      {assignments
        ? "Add tasks in your study plan or import Canvas assignments."
        : data.tasks.length && limit
          ? "All caught up for now."
          : "Add a task or build a plan from your course activity."}
    </p>
  );
}

export function Progress({ data }: { data: Study }) {
  const complete = data.tasks.filter((t) => t.done);
  const done = complete.length;
  const count = data.tasks.length;
  return (
    <section className="panel stack">
      <h2>Your progress</h2>
      <div>
        <div className="between">
          <strong>
            {done} of {count} tasks
          </strong>
          <small>
            {complete.reduce((sum, t) => sum + t.minutes, 0)} min completed
          </small>
        </div>
        <progress value={done} max={count || 1} />
      </div>
      <h3>Quiz accuracy by topic</h3>
      {!data.topics.length && (
        <Link className="textlink" to="/quiz">
          Take a quiz to find areas for review <ArrowRight />
        </Link>
      )}
      {data.topics.map((t) => (
        <div key={t.topic}>
          <div className="between">
            <span>{t.topic}</span>
            <small>
              {t.correct} / {t.total}
            </small>
          </div>
          <progress max={t.total} value={t.correct} />
        </div>
      ))}
    </section>
  );
}

export function Assignments() {
  const study = useStudy();
  return (
    <section className="panel">
      <div className="between">
        <h2>Course assignments</h2>
        <Link className="textlink" to="/integrations">
          Import Canvas <ArrowRight />
        </Link>
      </div>
      <Notice text={study.error} />
      <TaskList study={study} assignments />
      {study.data?.deadlines.map((d) => (
        <div className="task" key={d.id}>
          <CalendarPlus size={17} />
          <span className="grow">{d.title}</span>
          <small>{dayText(d.day)}</small>
        </div>
      ))}
    </section>
  );
}

export function Planner() {
  const study = useStudy();
  const { act, busy, data, error } = study;
  const start = today();
  const [day, setDay] = useState(today);
  const week = useMemo(() => {
    const counts = new Map<string, { tasks: number; dates: number }>();
    for (const task of data?.tasks ?? []) {
      if (!task.day || task.done) continue;
      const count = counts.get(task.day) ?? { tasks: 0, dates: 0 };
      count.tasks++;
      counts.set(task.day, count);
    }
    for (const deadline of data?.deadlines ?? []) {
      const count = counts.get(deadline.day) ?? { tasks: 0, dates: 0 };
      count.dates++;
      counts.set(deadline.day, count);
    }
    return Array.from({ length: 7 }, (_, i) => {
      const d = new Date(start + "T12:00:00");
      d.setDate(d.getDate() + i);
      const iso = new Date(d.getTime() - d.getTimezoneOffset() * 60000)
        .toISOString()
        .slice(0, 10);
      const { tasks, dates } = counts.get(iso) ?? { tasks: 0, dates: 0 };
      return {
        iso,
        label:
          i === 0
            ? "Today"
            : d.toLocaleDateString("en-US", { weekday: "short" }),
        number: d.getDate(),
        tasks,
        dates,
      };
    });
  }, [start, data]);
  const [filter, setFilter] = useState("");
  const [title, setTitle] = useState("");
  const [minutes, setMinutes] = useState(25);
  const [note, setNote] = useState("");
  async function add(e: FormEvent) {
    e.preventDefault();
    if (await act(() => send("tasks", { day, title, minutes }))) setTitle("");
  }
  return (
    <div className="stack">
      <div className="between">
        <h1>Study plan</h1>
        <button className="secondary" onClick={() => act(calendar)}>
          <Download />
          Calendar
        </button>
      </div>
      <Notice text={error} />
      <section className="weekstrip" aria-label="Next seven days">
        <div className="between week-heading">
          <h2>
            {dayText(start)} – {dayText(week[6].iso)}
          </h2>
          <small className="row">
            <span>
              <i className="dot" />
              Open tasks
            </span>
            <span>
              <i className="dot due" />
              Deadlines
            </span>
          </small>
        </div>
        {week.map(({ iso, label, number, tasks, dates }) => {
          return (
            <button
              key={iso}
              aria-current={iso === start ? "date" : undefined}
              aria-pressed={filter === iso}
              aria-label={
                dayText(iso) +
                ", " +
                tasks +
                " open tasks, " +
                dates +
                " deadlines"
              }
              onClick={() => {
                setFilter(filter === iso ? "" : iso);
                setDay(filter === iso ? start : iso);
              }}
            >
              <span>{label}</span>
              <strong>{number}</strong>
              <div>
                {tasks > 0 && <i className="dot" />}
                {dates > 0 && <i className="dot due" />}
              </div>
            </button>
          );
        })}
      </section>
      <div className="split">
        <div className="stack">
          <section className="panel stack">
            <h2>Plan your week</h2>
            <p className="muted">
              Fill open days using deadlines, due cards and missed topics. Keep
              existing sessions in place.
            </p>
            <div className="row">
              <select
                aria-label="Session length"
                className="field fit"
                value={minutes}
                onChange={(e) => setMinutes(+e.target.value)}
              >
                {[15, 25, 45, 60, 90].map((n) => (
                  <option value={n} key={n}>
                    {n} min
                  </option>
                ))}
              </select>
              <button
                className="primary"
                disabled={busy}
                onClick={async () => {
                  setNote("");
                  setFilter("");
                  if (
                    await act(() => send("plan", { minutes, today: today() }))
                  )
                    setNote("Your next seven days are up to date.");
                }}
              >
                <CalendarPlus />
                Build my plan
              </button>
            </div>
            {note && <small role="status">{note}</small>}
          </section>
          <section className="panel">
            <div className="between">
              <h2>
                {filter ? "Tasks · " + dayText(filter) : "Tasks & sessions"}
              </h2>
              {filter && (
                <button
                  className="textlink"
                  onClick={() => {
                    setFilter("");
                    setDay(start);
                  }}
                >
                  Show all dates
                </button>
              )}
            </div>
            <form className="row my-4" onSubmit={add}>
              <input
                className="field grow basis-36"
                aria-label="Task name"
                placeholder="Add a task…"
                required
                maxLength={255}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
              <input
                className="field fit"
                aria-label="Task date"
                type="date"
                value={day}
                required
                onChange={(e) => {
                  setDay(e.target.value);
                  setFilter("");
                }}
              />
              <button className="primary" disabled={busy || !title.trim()}>
                <Plus />
                Add
              </button>
            </form>
            <TaskList study={study} selected={filter} />
          </section>
        </div>
        <div className="stack">
          {data && <Progress data={data} />}
          <section className="panel">
            <h2>Course deadlines</h2>
            {data?.deadlines.map((e) => (
              <div key={e.id} className="task between">
                {e.title}
                <small>{dayText(e.day)}</small>
              </div>
            ))}
            {!data?.deadlines.length && (
              <p className="empty">
                Add a schedule in Resources to see deadlines here.
              </p>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}

// The mutation response is authoritative for the changed card. Reconcile
// with other tabs on return, or after a rejected edit.
function useDeck() {
  const [cards, setCards] = useState<Card[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const version = useRef(0);
  const refresh = useCallback(async () => {
    const id = ++version.current;
    try {
      const next = await request<Card[]>("/api/cards");
      if (id === version.current) setCards(next);
    } catch (e) {
      if (id === version.current) setError(errorDetail(e));
    } finally {
      if (id === version.current) setLoading(false);
    }
  }, []);
  useEffect(() => {
    refresh();
    const visible = () => {
      if (!document.hidden) refresh();
    };
    document.addEventListener("visibilitychange", visible);
    return () => document.removeEventListener("visibilitychange", visible);
  }, [refresh]);
  async function act(work: () => Promise<Card | number>) {
    if (busy || loading) return false;
    setBusy(true);
    setError("");
    try {
      const result = await work();
      version.current++;
      setCards((prev) => {
        if (typeof result === "number")
          return prev.filter((c) => c.id !== result);
        const next = prev.filter((c) => c.id !== result.id);
        next.push(result);
        return next.sort((a, b) =>
          a.due === b.due ? a.id - b.id : a.due < b.due ? -1 : 1,
        );
      });
      return true;
    } catch (e) {
      setError(errorDetail(e));
      await refresh();
      return false;
    } finally {
      setBusy(false);
    }
  }
  return { cards, busy: busy || loading, loading, error, act };
}
export function Flashcards() {
  const { cards, act, busy, loading, error } = useDeck();
  const [limit, setLimit] = useState(30);
  const [front, setFront] = useState(""),
    [back, setBack] = useState("");
  const [show, setShow] = useState(false);
  const [last, setLast] = useState(0);
  const current = today();
  const due = cards.filter((c) => c.due <= current);
  const card = due.find((c) => c.id !== last) || due[0];
  async function add(e: FormEvent) {
    e.preventDefault();
    if (await act(() => send<Card>("cards", { front, back, today: today() }))) {
      setFront("");
      setBack("");
      setShow(false);
    }
  }
  return (
    <div className="stack">
      <h1>Flashcards</h1>
      <Notice text={error} />
      <div className="split">
        <div className="stack">
          <section className="panel recall">
            <div className="between">
              <h2>Review</h2>
              <small>{due.length} due today</small>
            </div>
            {loading ? (
              <p role="status">Loading deck…</p>
            ) : card ? (
              <>
                <div className="face">
                  <h2>{card.front}</h2>
                  {show && <p>{card.back}</p>}
                </div>
                {show ? (
                  <div className="row justify-center">
                    {(["again", "good", "easy"] as const).map((rating, i) => (
                      <button
                        className={i === 1 ? "primary" : "secondary"}
                        disabled={busy}
                        key={rating}
                        onClick={async () => {
                          if (
                            await act(() =>
                              send<Card>("cards/" + card.id + "/review", {
                                rating,
                                today: today(),
                              }),
                            )
                          ) {
                            setLast(card.id);
                            setShow(false);
                          }
                        }}
                      >
                        {["Again", "Good", "Easy"][i]} ·{" "}
                        {i === 0
                          ? "now"
                          : Math.min(
                              365,
                              i === 1
                                ? Math.max(1, card.interval_days * 2)
                                : Math.max(4, card.interval_days * 3),
                            ) + "d"}
                      </button>
                    ))}
                  </div>
                ) : (
                  <button
                    className="primary self-center"
                    onClick={() => setShow(true)}
                  >
                    Show answer
                  </button>
                )}
              </>
            ) : (
              <div className="quiet">
                {cards.length ? <Check /> : <Layers />}
                <strong>
                  {cards.length ? "All caught up" : "Start your deck"}
                </strong>
                <small>
                  {cards.length
                    ? "Next review on " + dayText(cards[0].due)
                    : "Add a question and answer to practice recall."}
                </small>
              </div>
            )}
          </section>
          {cards.length > 0 && (
            <section className="panel">
              <div className="between">
                <h2>Deck</h2>
                <small>
                  {cards.length} {cards.length === 1 ? "card" : "cards"}
                </small>
              </div>
              {cards.slice(0, limit).map((c) => (
                <div key={c.id} className="task">
                  <details className="grow">
                    <summary>{c.front}</summary>
                    <p className="muted">{c.back}</p>
                  </details>
                  <small>
                    {c.due <= current ? "Due" : dayText(c.due)} · {c.reviews}{" "}
                    reviews
                  </small>
                  <button
                    className="icon"
                    aria-label="Delete card"
                    disabled={busy}
                    onClick={() => {
                      if (confirm("Delete this card?")) {
                        setShow(false);
                        act(async () => {
                          await send("cards/" + c.id, undefined, "DELETE");
                          return c.id;
                        });
                      }
                    }}
                  >
                    <Trash2 />
                  </button>
                </div>
              ))}
              {cards.length > limit && (
                <button
                  className="textlink mt-4"
                  onClick={() => setLimit(limit + 30)}
                >
                  Show more cards ({cards.length - limit} remaining)
                </button>
              )}
            </section>
          )}
        </div>
        <form className="panel stack" onSubmit={add}>
          <h2>New flashcard</h2>
          <label>
            Question
            <textarea
              className="field"
              value={front}
              required
              maxLength={2000}
              rows={3}
              onChange={(e) => setFront(e.target.value)}
            />
          </label>
          <label>
            Answer
            <textarea
              className="field"
              required
              maxLength={6000}
              value={back}
              rows={4}
              onChange={(e) => setBack(e.target.value)}
            />
          </label>
          <button
            className="primary"
            disabled={busy || !front.trim() || !back.trim()}
          >
            <Plus />
            Add card
          </button>
          <small>
            Review difficult cards again now. Correct recalls extend the
            interval up to a year.
          </small>
        </form>
      </div>
    </div>
  );
}

export function Chat() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(true),
    [error, setError] = useState(""),
    [question, setQuestion] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const [pending, setPending] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    request<Turn[]>("/api/chat")
      .then(setTurns)
      .catch((e) => setError(errorDetail(e)))
      .finally(() => {
        setBusy(false);
        setLoading(false);
      });
  }, []);
  useEffect(() => {
    if (pending || turns.length)
      end.current?.scrollIntoView({ block: "nearest" });
  }, [turns, pending]);
  async function ask(e: FormEvent) {
    e.preventDefault();
    if (busy || !question.trim()) return;
    setBusy(true);
    setError("");
    try {
      setPending(question.trim());
      setQuestion("");
      const turn = await send<Turn>("chat", { question: question.trim() });
      setTurns((prev) => [...prev, turn]);
    } catch (e) {
      setQuestion(question);
      setError(errorDetail(e));
    } finally {
      setPending("");
      setBusy(false);
    }
  }
  return (
    <div className="stack">
      <div className="between">
        <h1>Ask Copilot</h1>
        {turns.length > 0 && (
          <button
            className="secondary"
            disabled={busy}
            onClick={async () => {
              if (confirm("Clear this course’s conversation?")) {
                setBusy(true);
                setError("");
                try {
                  await send("chat", undefined, "DELETE");
                  setTurns([]);
                } catch (e) {
                  setError(errorDetail(e));
                } finally {
                  setBusy(false);
                }
              }
            }}
          >
            Clear chat
          </button>
        )}
      </div>
      <div className="stack chat">
        {!loading && !pending && !turns.length && (
          <section className="panel face">
            <MessageCircle />
            <h2>What would you like to understand?</h2>
            <p>
              Ask about material in this course. Open a citation to check the
              original passage.
            </p>
            <div className="row justify-center">
              {[
                "Summarize the key concepts",
                "What should I review for the exam?",
              ].map((q) => (
                <button
                  key={q}
                  className="secondary"
                  onClick={() => {
                    setQuestion(q);
                    input.current?.focus();
                  }}
                >
                  {q}
                  <ChevronRight />
                </button>
              ))}
            </div>
            <Link className="textlink" to="/resources">
              <FilePlus2 />
              Add course material
            </Link>
          </section>
        )}
        {turns.map((t) => (
          <article className="stack" key={t.id}>
            <p className="bubble">{t.question}</p>
            <div className="panel stack">
              <p className="whitespace-pre-wrap">{t.answer}</p>
              {t.sources.map((s, i) => (
                <div key={i} className="citation">
                  <strong>{s.title}</strong>
                  <blockquote>{s.excerpt}</blockquote>
                  <SourceRefs refs={[s]} />
                </div>
              ))}
            </div>
          </article>
        ))}
        {pending && <p className="bubble">{pending}</p>}
        {(pending || loading) && (
          <div className="row muted" role="status">
            <span className="spinner" aria-hidden />
            {pending
              ? "Searching your materials and checking citations…"
              : "Loading conversation…"}
          </div>
        )}
        <div ref={end} className="chat-end" />
        <Notice text={error} />
        <form className="composer" onSubmit={ask}>
          <textarea
            rows={2}
            ref={input}
            aria-label="Ask a question"
            placeholder={
              pending
                ? "Waiting for a response…"
                : "Ask a question about this course…"
            }
            value={question}
            readOnly={busy}
            maxLength={2000}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                e.currentTarget.form?.requestSubmit();
              }
            }}
          />
          <button
            className="primary"
            aria-label="Send question"
            disabled={busy || !question.trim()}
          >
            <Send />
          </button>
        </form>
        <small>
          Your AI provider receives relevant course text. OpenAI indexes
          materials on first use. Charges may apply.
        </small>
      </div>
    </div>
  );
}

export function Integrations() {
  const [url, setUrl] = useState(""),
    [token, setToken] = useState(""),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);
  async function sync(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const r = await send<{ count: number }>("canvas/import", {
        url,
        token,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
      });
      setNotice(r.count + " assignments imported or updated.");
    } catch (e) {
      setError(errorDetail(e));
    } finally {
      setBusy(false);
      setToken("");
    }
  }
  return (
    <div className="stack">
      <h1>Integrations</h1>
      <Notice text={error} />
      <div className="split">
        <form className="panel stack" onSubmit={sync}>
          <h2 className="row">
            <span className="tool-mark">
              <GraduationCap />
            </span>
            Canvas LMS
          </h2>
          <p className="muted">
            Import assignments and due dates. Reimporting keeps your completion
            history.
          </p>
          <label>
            Canvas course URL
            <input
              className="field"
              type="url"
              required
              value={url}
              placeholder="https://school.instructure.com/courses/123"
              onChange={(e) => setUrl(e.target.value)}
            />
          </label>
          <label>
            Personal access token
            <input
              className="field"
              autoComplete="off"
              type="password"
              value={token}
              required
              onChange={(e) => setToken(e.target.value)}
            />
          </label>
          <small>
            Use your institution’s Canvas site. The app sends the token only to
            the selected Canvas host and does not save it.
          </small>
          <button
            className="primary"
            disabled={busy || !url.trim() || !token.trim()}
          >
            {busy ? "Importing…" : "Import assignments"}
          </button>
          {notice && (
            <Link className="textlink" to="/assignments">
              {notice} View assignments <ArrowRight />
            </Link>
          )}
        </form>
        <section className="panel stack">
          <h2 className="row">
            <span className="tool-mark">
              <CalendarPlus />
            </span>
            Calendar export
          </h2>
          <p className="muted">
            Export deadlines and open dated tasks to Apple Calendar, Google
            Calendar or Outlook. Download again when dates change.
          </p>
          <button
            className="secondary"
            onClick={() => calendar().catch((e) => setError(errorDetail(e)))}
          >
            <Download />
            Download .ics
          </button>
        </section>
      </div>
    </div>
  );
}
