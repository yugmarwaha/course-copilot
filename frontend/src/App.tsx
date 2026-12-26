import {
  CalendarDays,
  CheckSquare,
  ChevronDown,
  FileText,
  Layers,
  LayoutDashboard,
  Menu,
  MessageCircle,
  Moon,
  PencilLine,
  Plus,
  Sun,
  X,
  ListChecks,
  Check,
  Plug,
  Library,
} from "lucide-react";
import { useState, useEffect, useRef, type FormEvent } from "react";
import {
  NavLink,
  Route,
  Routes,
  Navigate,
  useLocation,
} from "react-router-dom";
import { AssignmentTracker } from "./pages/AssignmentTracker";
import { CheatSheet } from "./pages/CheatSheet";
import { Dashboard } from "./pages/Dashboard";
import { Quiz } from "./pages/Quiz";
import { Resources } from "./pages/Resources";
import { Planner, Flashcards, Chat, Integrations } from "./pages/Study";
import { courseId, request, errorDetail } from "./lib/api";
import { send, type Course } from "./lib/study";

const links = [
  ["/", "Overview", LayoutDashboard],
  ["/resources", "Resources", Library],
  ["/assignments", "Assignments", CheckSquare],
  ["/planner", "Study plan", CalendarDays],
  ["/chat", "Ask Copilot", MessageCircle],
  ["/quiz", "Quizzes", ListChecks],
  ["/cards", "Flashcards", Layers],
  ["/cheat-sheet", "Cheat sheet", FileText],
  ["/integrations", "Integrations", Plug],
] as const;
const colors = ["indigo", "jade", "coral", "amber", "blue", "plum"];

function Editor({ course, onClose }: { course?: Course; onClose: () => void }) {
  const [color, setColor] = useState(course?.color || colors[0]);
  const [name, setName] = useState(course?.name || "");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const modal = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    modal.current?.showModal();
  }, []);
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const result = await send<Course>(
        course ? "courses/" + course.id : "courses",
        { color, name },
        course ? "PUT" : "POST",
      );
      location.assign("/c/" + result.id + "/");
    } catch (e) {
      setError(errorDetail(e));
      setBusy(false);
    }
  }
  return (
    <dialog
      ref={modal}
      onCancel={onClose}
      aria-labelledby="course-title"
      className="editor"
    >
      <form onSubmit={save} className="stack">
        <div className="between">
          <h2 id="course-title">
            {course ? "Edit course" : "Create a course"}
          </h2>
          <button
            type="button"
            className="icon"
            aria-label="Close"
            onClick={onClose}
          >
            <X />
          </button>
        </div>
        <label>
          Course name
          <input
            autoFocus
            className="field"
            maxLength={100}
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Cognitive Psychology"
          />
        </label>
        <fieldset>
          <legend>Course color</legend>
          <div className="row">
            {colors.map((c) => (
              <button
                key={c}
                type="button"
                data-tone={c}
                className="swatch"
                aria-label={c}
                aria-pressed={color === c}
                onClick={() => setColor(c)}
              >
                {color === c && <Check size={17} />}
              </button>
            ))}
          </div>
        </fieldset>
        {error && <p role="alert">{error}</p>}
        <button className="primary" disabled={busy || !name.trim()}>
          {course ? "Save changes" : "Create course"}
        </button>
      </form>
    </dialog>
  );
}

export default function App() {
  const [courses, setCourses] = useState<Course[]>([]);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const openButton = useRef<HTMLButtonElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const workspace = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const media = matchMedia("(max-width: 1000px)");
    const close = () => setOpen(false);
    media.addEventListener("change", close);
    workspace.current?.setAttribute("inert", "");
    closeButton.current?.focus();
    return () => {
      media.removeEventListener("change", close);
      workspace.current?.removeAttribute("inert");
      openButton.current?.focus({ preventScroll: true });
    };
  }, [open]);
  const [menu, setMenu] = useState(false);
  const [edit, setEdit] = useState<"new" | "edit" | null>(null);
  const [dark, setDark] = useState(
    document.documentElement.classList.contains("dark"),
  );
  const { pathname } = useLocation();
  const course = courses.find((c) => c.id === courseId);
  useEffect(() => {
    request<Course[]>("/api/courses")
      .then((rows) => {
        setCourses(rows);
        localStorage.setItem("course", String(courseId));
      })
      .catch((e) => setError(errorDetail(e)));
  }, []);
  useEffect(() => {
    setOpen(false);
    setMenu(false);
    scrollTo(0, 0);
    document.title =
      (links.find((l) => l[0] === pathname)?.[1] || "Overview") +
      " · " +
      (course?.name || "Course Copilot");
  }, [pathname, course]);
  useEffect(() => {
    const escape = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (edit) return;
        if (menu) setMenu(false);
        else setOpen(false);
      }
    };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [menu, edit]);
  if (error || (!course && courses.length))
    return (
      <main className="p-10">
        <p>{error || "Course not found."}</p>
        <a className="secondary" href="/c/1/">
          Open default course
        </a>
      </main>
    );
  if (!course)
    return (
      <div role="status" className="p-12">
        Opening course…
      </div>
    );
  return (
    <div className="shell" data-tone={course.color}>
      {open && (
        <button
          aria-label="Dismiss navigation"
          className="veil"
          onClick={() => setOpen(false)}
        />
      )}
      <aside
        id="course-navigation"
        className={"rail print:hidden " + (open ? "visible-rail" : "")}
      >
        <div className="brand">
          <img src="/copilot.svg" width="34" height="34" alt="" />
          Course Copilot
          <button
            className="mobile icon"
            ref={closeButton}
            aria-label="Close menu"
            onClick={() => setOpen(false)}
          >
            <X />
          </button>
        </div>
        <div className="chooser">
          <button
            aria-expanded={menu}
            className="switch"
            onClick={() => setMenu(!menu)}
          >
            <i className="tile">{course.name[0].toUpperCase()}</i>
            <span className="truncate">{course.name}</span>
            <ChevronDown size={16} />
          </button>
          {menu && (
            <>
              <button
                className="clickaway"
                aria-label="Close courses"
                onClick={() => setMenu(false)}
              />
              <div className="dropdown">
                {courses.map((c) => (
                  <a
                    href={"/c/" + c.id + "/"}
                    key={c.id}
                    aria-current={c.id === courseId ? "true" : undefined}
                    data-tone={c.color}
                  >
                    <i className="dot" />
                    <span className="truncate">{c.name}</span>
                    {c.id === courseId && <Check size={15} />}
                  </a>
                ))}
                <hr />
                <button
                  onClick={() => {
                    setEdit("edit");
                    setMenu(false);
                  }}
                >
                  <PencilLine size={15} />
                  Edit course
                </button>
                <button
                  onClick={() => {
                    setEdit("new");
                    setMenu(false);
                  }}
                >
                  <Plus size={15} />
                  New course
                </button>
              </div>
            </>
          )}
        </div>
        <nav>
          {links.map(([path, title, Icon], i) => (
            <div key={path}>
              {[0, 4, 8].includes(i) && (
                <div className="eyebrow">
                  {i === 0
                    ? "Workspace"
                    : i === 4
                      ? "Study tools"
                      : "Connections"}
                </div>
              )}
              <NavLink end to={path} onClick={() => setOpen(false)}>
                <Icon />
                {title}
              </NavLink>
            </div>
          ))}
        </nav>
        <div className="railfoot">
          <button onClick={() => setEdit("new")}>
            <Plus />
            New course
          </button>
          <button
            aria-label="Toggle theme"
            title={dark ? "Switch to light theme" : "Switch to dark theme"}
            aria-pressed={dark}
            className="icon"
            onClick={() => {
              document.documentElement.classList.toggle("dark", !dark);
              localStorage.setItem("theme", dark ? "light" : "dark");
              setDark(!dark);
            }}
          >
            {dark ? <Sun /> : <Moon />}
          </button>
        </div>
      </aside>
      <div className="workspace" ref={workspace}>
        <header className="topbar print:hidden">
          <button
            className="mobile icon"
            ref={openButton}
            aria-controls="course-navigation"
            aria-expanded={open}
            aria-label="Open menu"
            onClick={() => setOpen(true)}
          >
            <Menu />
          </button>
          <i className="dot" />
          <span className="truncate">{course.name}</span>
          <span className="slash">/</span>
          {links.find((l) => l[0] === pathname)?.[1]}
          <time>
            {new Date().toLocaleDateString("en-US", {
              weekday: "long",
              month: "long",
              day: "numeric",
            })}
          </time>
        </header>
        <main className="canvas">
          <Routes>
            <Route
              path="/"
              element={
                <Dashboard course={course} edit={() => setEdit("edit")} />
              }
            />
            <Route path="/resources" element={<Resources />} />
            <Route path="/assignments" element={<AssignmentTracker />} />
            <Route path="/quiz" element={<Quiz />} />
            <Route path="/cheat-sheet" element={<CheatSheet />} />
            <Route path="/planner" element={<Planner />} />
            <Route path="/chat" element={<Chat />} />
            <Route path="/cards" element={<Flashcards />} />
            <Route path="/integrations" element={<Integrations />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </div>
      {edit && (
        <Editor
          course={edit === "edit" ? course : undefined}
          onClose={() => setEdit(null)}
        />
      )}
    </div>
  );
}
