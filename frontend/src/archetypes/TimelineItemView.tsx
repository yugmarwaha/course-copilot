import type { ArchetypeRendererProps } from "./registry";
import { SourceRefs } from "./SourceRefs";
export function TimelineItemView({ payload: p }: ArchetypeRendererProps) {
  const date = String(p.date || "");
  return (
    <article className="entry timeline">
      <time dateTime={date}>{date}</time>
      <div>
        <h3>{String(p.title)}</h3>
        <p>{String(p.description || "")}</p>
        <SourceRefs refs={p.source_refs} />
      </div>
    </article>
  );
}
