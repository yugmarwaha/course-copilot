import type { ArchetypeRendererProps } from "./registry";
import { SourceRefs } from "./SourceRefs";
export function StatusItemView({ payload: p }: ArchetypeRendererProps) {
  return (
    <article className="entry">
      <div className="between">
        <h3>{String(p.label)}</h3>
        {typeof p.state === "string" && (
          <span className="badge" data-state={p.state}>
            {p.state.replaceAll("_", " ")}
          </span>
        )}
      </div>
      <p>{String(p.detail || "")}</p>
      <SourceRefs refs={p.source_refs} />
    </article>
  );
}
