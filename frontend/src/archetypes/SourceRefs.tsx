import { useRef, useState } from "react";
import { FileText, X } from "lucide-react";
import { api, type SourceRef } from "../lib/api";
export function SourceRefs({ refs }: { refs: SourceRef[] }) {
  const [selected, setSelected] = useState<SourceRef>();
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const request = useRef(0);
  async function open(ref: SourceRef) {
    const current = ++request.current;
    setSelected(ref);
    setTitle("Source " + ref.resource_item_id);
    setBody("Loading…");
    dialog.current?.showModal();
    try {
      const item = await api.resourceItem(ref.resource_item_id);
      if (request.current !== current) return;
      setTitle(item.title || item.path || item.locator);
      setBody(item.content || "No readable text in this source.");
    } catch {
      if (request.current === current)
        setBody("This source is no longer available.");
    }
  }
  return (
    <div className="sources">
      {refs.map((r, i) => (
        <button
          key={i}
          title={r.excerpt || "View evidence"}
          onClick={() => open(r)}
        >
          <FileText />
          Source {r.resource_item_id}
        </button>
      ))}
      <dialog
        ref={dialog}
        className="editor reader"
        aria-label="Source details"
      >
        <div className="stack">
          <div className="between">
            <div className="eyebrow">Course source</div>
            <button
              className="icon"
              aria-label="Close source"
              onClick={() => dialog.current?.close()}
            >
              <X />
            </button>
          </div>
          <h2>{title}</h2>
          {selected?.excerpt && (
            <blockquote className="citation">{selected.excerpt}</blockquote>
          )}
          {selected?.evidence && (
            <pre className="excerpt">
              {JSON.stringify(selected.evidence, null, 2)}
            </pre>
          )}
          <p className="excerpt">{body}</p>
        </div>
      </dialog>
    </div>
  );
}
