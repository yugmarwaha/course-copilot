import { usePolling } from "../lib/usePolling";
import { Link } from "react-router-dom";
import {
  ArrowUpRight,
  ChevronRight,
  Files,
  ArrowRight,
  Pencil,
  Library,
  Layers,
  ListChecks,
  CalendarDays,
  MessageCircle,
  Plus,
} from "lucide-react";
import { CalendarArt } from "../components/CalendarArt";
import { today, useStudy, type Study, type Course } from "../lib/study";
import { TaskList, Notice } from "./Study";
import { useCallback, useRef, useState } from "react";
import {
  errorDetail,
  api,
  request,
  type Agent,
  type CostSummary,
  type DashboardCard,
} from "../lib/api";
import { getRenderer, UnknownArchetype } from "../archetypes/registry";
import { CostPanel } from "../components/CostPanel";

type WeekFilter = "all" | "this" | "next";

function inWeek(dateString: string, which: "this" | "next"): boolean {
  const date = new Date(dateString + "T00:00:00");
  if (isNaN(date.getTime())) return true;
  const now = new Date();
  const day = (now.getDay() + 6) % 7; // Monday = 0
  const monday = new Date(now);
  monday.setDate(now.getDate() - day);
  monday.setHours(0, 0, 0, 0);
  const start = new Date(monday);
  if (which === "next") start.setDate(start.getDate() + 7);
  const end = new Date(start);
  end.setDate(end.getDate() + 7);
  return date >= start && date < end;
}

export function Dashboard({
  course,
  edit,
}: {
  course: Course;
  edit: () => void;
}) {
  const [cards, setCards] = useState<DashboardCard[]>([]);
  const [runs, setRuns] = useState<Record<string, string>>({});
  const [week, setWeek] = useState<WeekFilter>("all");
  const [error, setError] = useState<string | null>(null);

  const [costs, setCosts] = useState<CostSummary>();
  const latest = useRef(0);
  const [sending, setSending] = useState<Set<string>>(new Set());
  const load = useCallback(async () => {
    const version = ++latest.current;
    const fresh = await request<{
      dashboard: DashboardCard[];
      study: Study;
      agents: Agent[];
      costs: CostSummary;
    }>("/api/overview?compact=true");
    if (version !== latest.current) return fresh.study;
    setCards(fresh.dashboard);
    setCosts(fresh.costs);
    const statuses: Record<string, string> = {};
    for (const agent of fresh.agents) {
      const run = agent.latest_run;
      if (run && run.status !== "succeeded")
        statuses[agent.manifest.agent_id] =
          run.status === "failed" ? run.error || "Run failed" : run.status;
    }
    setRuns((prev) =>
      Object.keys(prev).length === Object.keys(statuses).length &&
      Object.keys(statuses).every((k) => prev[k] === statuses[k])
        ? prev
        : statuses,
    );
    setError(null);
    return fresh.study;
  }, []);
  const study = useStudy(load);
  const { data, refresh } = study;
  const date = today();
  const due =
    data &&
    Object.entries(data.reviews_by_day ?? {}).reduce(
      (sum, [day, count]) => sum + (day <= date ? count : 0),
      0,
    );
  const active = data?.tasks.filter((t) => !t.done).length;
  const total = data?.topics.reduce((n, t) => n + t.total, 0) || 0;
  const score = data?.topics.reduce((n, t) => n + t.correct, 0) || 0;
  const empty = data?.resources === 0;

  const poll = useCallback(
    () => refresh().catch((e) => setError(errorDetail(e))),
    [refresh],
  );
  usePolling(poll);

  async function runNow(agentId: string) {
    // The explicit button always forces a fresh run; cache hits still
    // happen on automatic (resource-change) triggers.
    try {
      setSending((prev) => new Set(prev).add(agentId));
      await api.triggerRun(agentId, undefined, true);
      await refresh();
    } catch (e) {
      setError(errorDetail(e));
    } finally {
      setSending((prev) => {
        const next = new Set(prev);
        next.delete(agentId);
        return next;
      });
    }
  }

  return (
    <div className="overview-page">
      <section className="course-heading between">
        <div>
          <div className="row">
            <h1>{course.name}</h1>
            <button
              className="icon"
              aria-label="Edit course"
              title="Edit course"
              onClick={edit}
            >
              <Pencil />
            </button>
          </div>
          <p className="muted">
            {!data
              ? "Loading course…"
              : empty
                ? "Add your syllabus or notes to get started."
                : active
                  ? `${active} open task${active === 1 ? "" : "s"} in your study plan.`
                  : "Your study plan is up to date."}
          </p>
        </div>
        <Link className="primary" to="/resources">
          <Plus />
          Add resources
        </Link>
      </section>
      <Notice text={study.error || error || ""} />
      <section className="metrics">
        {(
          [
            [Library, "Resources", data?.resources, "/resources"],
            [CalendarDays, "Open tasks", active, "/planner"],
            [Layers, "Cards due", due, "/cards"],
            [
              ListChecks,
              "Quiz accuracy",
              total ? Math.round((100 * score) / total) + "%" : "—",
              "/quiz",
            ],
          ] as const
        ).map(([Icon, label, value, path]) => (
          <Link key={label} to={path}>
            <small>
              <Icon />
              {label}
            </small>
            <strong>{value ?? "—"}</strong>
            <ArrowUpRight size={15} />
          </Link>
        ))}
      </section>
      <div className="split">
        <section className="panel">
          <div className="between">
            <h2>Up next</h2>
            <Link className="textlink" to="/planner">
              Study plan <ArrowRight />
            </Link>
          </div>
          {data && active === 0 ? (
            <div className="quiet schedule-empty">
              <CalendarArt />
              <strong>
                {data.tasks.length ? "All caught up" : "No tasks scheduled"}
              </strong>
              <Link className="secondary" to="/planner">
                <Plus />
                Add a task
              </Link>
            </div>
          ) : (
            <TaskList study={study} limit={4} />
          )}
        </section>
        <section className="panel">
          <h2>Study tools</h2>
          {(
            [
              [MessageCircle, "Ask Copilot", "Answers with citations", "/chat"],
              [ListChecks, "Take a quiz", "Test your understanding", "/quiz"],
              [Layers, "Review flashcards", "Practice active recall", "/cards"],
            ] as const
          ).map(([Icon, title, caption, path]) => (
            <Link key={title} to={path} className="tool">
              <span className="tool-mark">
                <Icon />
              </span>
              <div>
                <strong>{title}</strong>
                <small>{caption}</small>
              </div>
              <ChevronRight />
            </Link>
          ))}
        </section>
      </div>
      {empty && cards.every((c) => !c.run && !runs[c.manifest.agent_id]) ? (
        <section className="panel insight-start">
          <Files aria-hidden />
          <div>
            <h2>Course insights</h2>
            <p className="muted">
              See upcoming deadlines and covered topics once you add a schedule
              or lecture notes.
            </p>
          </div>
          <Link to="/resources" className="textlink">
            Open library <ArrowRight />
          </Link>
        </section>
      ) : (
        <>
          <div className="between">
            <h2>Course insights</h2>
            <div className="segments">
              {(["all", "this", "next"] as const).map((option) => (
                <button
                  key={option}
                  onClick={() => setWeek(option)}
                  aria-pressed={week === option}
                >
                  {option === "all"
                    ? "All"
                    : option === "this"
                      ? "This week"
                      : "Next week"}
                </button>
              ))}
            </div>
          </div>

          <div className="insights">
            {cards.map((card) => {
              const Renderer = getRenderer(card.manifest.output_archetype);
              // The week toggle only applies to dated (timeline) items.
              const items =
                week === "all"
                  ? card.items
                  : card.items.filter(
                      (item) =>
                        card.manifest.output_archetype !== "timeline_item" ||
                        inWeek(String(item.payload.date ?? ""), week),
                    );
              const summary = card.run?.verification_summary;
              const id = card.manifest.agent_id;
              const status = runs[id];
              const processing =
                sending.has(id) ||
                ["queued", "running", "verifying"].includes(status);
              return (
                <section key={id} className="panel">
                  <div className="between">
                    <h2>{card.manifest.display_name}</h2>
                    <button
                      className="textlink"
                      disabled={processing}
                      onClick={() => runNow(id)}
                    >
                      {processing ? "Updating…" : "Refresh"}
                    </button>
                  </div>
                  {status && !processing && <Notice text={status} />}
                  {card.stale && card.run && (
                    <small>
                      Course material changed since the last update.
                    </small>
                  )}
                  {!items.length && (
                    <p className="empty">
                      {card.run
                        ? "No results for this period."
                        : card.manifest.output_archetype === "timeline_item"
                          ? "Add a schedule or assignment brief to see key dates."
                          : "Add a syllabus and notes to track covered topics."}
                    </p>
                  )}
                  {items.map((item) =>
                    Renderer ? (
                      <Renderer key={item.id} payload={item.payload} />
                    ) : (
                      <UnknownArchetype
                        key={item.id}
                        archetype={item.archetype}
                      />
                    ),
                  )}
                  {!!summary?.items_dropped && (
                    <small>
                      {summary.items_dropped} unverified items omitted
                    </small>
                  )}
                </section>
              );
            })}
          </div>
        </>
      )}
      <CostPanel usage={costs} />
    </div>
  );
}
