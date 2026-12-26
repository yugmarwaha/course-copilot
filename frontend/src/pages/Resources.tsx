import { usePolling } from "../lib/usePolling";
import { useCallback, useMemo, useEffect, useRef, useState } from "react";
import {
  ChevronDown,
  FileText,
  FolderOpen,
  GitBranch,
  Link2,
  RefreshCw,
  Search,
  Trash2,
  X,
  UploadCloud,
} from "lucide-react";
import { api, errorDetail, type Resource } from "../lib/api";
import { ItemTree } from "../components/ItemTree";
import { TagChips } from "../components/TagChips";
import { Notice } from "./Study";
const modes = [
  ["file", "Files", FileText],
  ["url", "Web link", Link2],
  ["repo", "Repository", GitBranch],
] as const;
type Mode = (typeof modes)[number][0];
export function Resources() {
  const [mode, select] = useState<Mode>("file");
  const [rows, setRows] = useState<Resource[]>([]);
  const [tags, setTags] = useState<string[]>([]);
  const [title, setTitle] = useState(""),
    [url, setUrl] = useState(""),
    [query, setQuery] = useState("");
  const [token, setToken] = useState(""),
    [saved, setSaved] = useState(false),
    [restricted, setRestricted] = useState(false);
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [drag, setDrag] = useState(false);
  const file = useRef<HTMLInputElement>(null),
    folder = useRef<HTMLInputElement>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  const latest = useRef(0);
  const load = useCallback(async () => {
    const version = ++latest.current;
    try {
      const next = await api.resources();
      if (version === latest.current) {
        setRows(next);
        setLoadError("");
      }
    } catch (e) {
      if (version === latest.current) setLoadError(errorDetail(e));
    } finally {
      if (version === latest.current) setLoading(false);
    }
  }, []);
  useEffect(() => {
    Promise.all([
      api.tags().then(setTags),
      api.credentialStatus("gitlab-pat").then((r) => setSaved(r.saved)),
      load(),
    ]).catch((e) => setError(errorDetail(e)));
  }, [load]);
  usePolling(
    load,
    rows.some((r) => ["pending", "ingesting"].includes(r.ingest_status))
      ? 1500
      : 5000,
  );
  async function act(work: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await work();
      await load();
    } catch (e) {
      setError(errorDetail(e));
    } finally {
      setBusy(false);
    }
  }
  async function upload(files: FileList | null) {
    if (!files?.length || busy) return;
    const items = Array.from(files);
    await act(async () => {
      await api.uploadResource(items, title);
      setTitle("");
    });
    if (file.current) file.current.value = "";
    if (folder.current) folder.current.value = "";
  }
  const needle = query.trim().toLocaleLowerCase();
  const index = useMemo(
    () =>
      rows.map((r) =>
        [
          r.title,
          r.locator,
          ...r.items.flatMap((i) => [i.path, i.title, ...i.tags]),
        ]
          .join(" ")
          .toLocaleLowerCase(),
      ),
    [rows],
  );
  const filtered = needle
    ? rows.filter((_, i) => index[i].includes(needle))
    : rows;
  const count = rows.reduce((n, r) => n + r.items.length, 0);
  return (
    <div className="stack">
      <div className="between">
        <h1>Resources</h1>
        <small>
          {!loading && (
            <>
              {rows.length} {rows.length === 1 ? "source" : "sources"} · {count}{" "}
              {count === 1 ? "item" : "items"}
            </>
          )}
        </small>
      </div>
      <section className="panel stack">
        <div className="segments">
          {modes.map(([id, label, Icon]) => (
            <button
              key={id}
              aria-pressed={id === mode}
              onClick={() => {
                select(id);
                setUrl("");
                setError("");
              }}
            >
              <Icon />
              {label}
            </button>
          ))}
        </div>
        {mode === "file" ? (
          <>
            <input
              ref={file}
              type="file"
              hidden
              multiple
              onChange={(e) => upload(e.target.files)}
            />
            <input
              ref={folder}
              type="file"
              hidden
              multiple
              {...{ webkitdirectory: "" }}
              onChange={(e) => upload(e.target.files)}
            />
            <div
              className={"drop " + (drag ? "hover" : "")}
              onDragOver={(e) => {
                e.preventDefault();
                setDrag(true);
              }}
              onDragLeave={() => setDrag(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDrag(false);
                upload(e.dataTransfer.files);
              }}
            >
              <UploadCloud size={32} strokeWidth={1.4} />
              <h2>Drop course files here</h2>
              <small>
                PDF, Markdown, text, CSV or JSON. Pick a folder to keep its
                structure.
              </small>
              <div className="row">
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() => file.current?.click()}
                >
                  Browse files
                </button>
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => folder.current?.click()}
                >
                  <FolderOpen />
                  Choose folder
                </button>
              </div>
            </div>
            <input
              className="field"
              value={title}
              aria-label="Upload title"
              placeholder="Optional title for your upload"
              onChange={(e) => setTitle(e.target.value)}
            />
          </>
        ) : (
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              act(async () => {
                await api.createResource({
                  kind: mode,
                  title,
                  locator: url.trim(),
                  credential_ref:
                    mode === "repo" && restricted ? "gitlab-pat" : undefined,
                });
                setUrl("");
                setTitle("");
              });
            }}
          >
            <div className="formpair">
              <label>
                {mode === "url" ? "Page URL" : "GitLab clone URL"}
                <input
                  className="field"
                  type="url"
                  required
                  placeholder={
                    mode === "url" ? "https://…" : "https://gitlab.com/…"
                  }
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                />
              </label>
              <label>
                Title
                <input
                  className="field"
                  placeholder="Optional"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                />
              </label>
            </div>
            {mode === "repo" ? (
              <>
                <label className="row">
                  <input
                    type="checkbox"
                    checked={restricted}
                    onChange={() => setRestricted(!restricted)}
                  />
                  Private repository
                </label>
                {restricted && (
                  <div className="stack">
                    <small>
                      {saved
                        ? "GitLab token saved."
                        : "A read_repository token is required."}{" "}
                      This encrypted credential is shared across courses.
                    </small>
                    <div className="row">
                      <input
                        type="password"
                        className="field grow basis-40"
                        aria-label="GitLab token"
                        autoComplete="off"
                        value={token}
                        onChange={(e) => setToken(e.target.value)}
                        placeholder="Personal access token"
                      />
                      <button
                        type="button"
                        className="secondary"
                        disabled={busy || !token.trim()}
                        onClick={() =>
                          act(async () => {
                            await api.saveCredential("gitlab-pat", token);
                            setToken("");
                            setSaved(true);
                          })
                        }
                      >
                        {saved ? "Replace token" : "Save token"}
                      </button>
                    </div>
                  </div>
                )}
              </>
            ) : (
              <small>
                Schedule and syllabus pages can also bring in linked readings,
                videos and project details.
              </small>
            )}
            <button
              className="primary self-start"
              disabled={
                busy || !url.trim() || (mode === "repo" && restricted && !saved)
              }
            >
              Add {mode === "repo" ? "repository" : "link"}
            </button>
          </form>
        )}
        <Notice text={error} />
        {busy && <small role="status">Updating resources…</small>}
      </section>
      <div className="between">
        <h2>Course library</h2>
        {rows.length > 0 && (
          <div className="searchbox">
            <Search size={16} />
            <input
              aria-label="Search library"
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  e.stopPropagation();
                  setQuery("");
                }
              }}
              placeholder="Search titles and tags"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            {query && (
              <button aria-label="Clear search" onClick={() => setQuery("")}>
                <X size={16} />
              </button>
            )}
          </div>
        )}
      </div>
      <Notice text={loadError} />
      {needle && (
        <small role="status">
          {filtered.length} of {rows.length} sources
        </small>
      )}
      <section className="panel library" aria-busy={loading}>
        {loading && (
          <div className="quiet" role="status">
            Loading library…
          </div>
        )}
        {!loading && !loadError && !filtered.length && (
          <div className="quiet">
            <FolderOpen />
            <strong>
              {rows.length ? "No matching materials" : "Your library is empty"}
            </strong>
            <small>
              {rows.length
                ? "Try a different title or tag."
                : "Start with a syllabus or your first set of notes."}
            </small>
          </div>
        )}
        {filtered.map((r) => (
          <article key={r.id}>
            <details
              open={expanded.has(r.id)}
              onToggle={(event) => {
                const open = event.currentTarget.open;
                setExpanded((prev) => {
                  if (prev.has(r.id) === open) return prev;
                  const next = new Set(prev);
                  if (open) next.add(r.id);
                  else next.delete(r.id);
                  return next;
                });
              }}
            >
              <summary>
                <ChevronDown size={17} />
                <span className="grow min-w-0">
                  <strong>{r.title || r.locator}</strong>
                  <small>
                    {r.kind}
                    {r.discovered_from_id ? " · Discovered" : ""} ·{" "}
                    {r.items.length} {r.items.length === 1 ? "item" : "items"}
                  </small>
                </span>
                <span className="badge" data-state={r.ingest_status}>
                  {r.ingest_status}
                </span>
              </summary>
              {expanded.has(r.id) && (
                <div className="stack">
                  <small>{r.locator}</small>
                  {r.items.length === 1 ? (
                    <>
                      <TagChips
                        vocabulary={tags}
                        tags={r.items[0].tags}
                        onChange={(t) =>
                          act(() => api.updateItemTags(r.items[0].id, t))
                        }
                      />
                      <p className="excerpt">{r.items[0].content_preview}</p>
                    </>
                  ) : (
                    <ItemTree
                      items={r.items}
                      vocabulary={tags}
                      onSaveTags={(id, t) =>
                        act(() => api.updateItemTags(id, t))
                      }
                      onBulkTags={(prefix, t) =>
                        act(() => api.bulkUpdateTags(r.id, prefix, t))
                      }
                    />
                  )}
                  <div className="row">
                    <button
                      className="secondary"
                      disabled={busy}
                      onClick={() => act(() => api.reingestResource(r.id))}
                    >
                      <RefreshCw />
                      Reprocess
                    </button>
                    <button
                      className="textlink danger"
                      disabled={busy}
                      onClick={() => {
                        if (confirm("Remove this source from the course?"))
                          act(() => api.deleteResource(r.id));
                      }}
                    >
                      <Trash2 />
                      Remove
                    </button>
                  </div>
                </div>
              )}
            </details>
            {r.ingest_error && <Notice text={r.ingest_error} />}
          </article>
        ))}
      </section>
    </div>
  );
}
