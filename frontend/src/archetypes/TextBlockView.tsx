import type { ArchetypeRendererProps } from "./registry";
import { SourceRefs } from "./SourceRefs";
export function TextBlockView({ payload: p }: ArchetypeRendererProps) {
  return (
    <article className="entry">
      <h3>{String(p.heading)}</h3>
      <p className="whitespace-pre-wrap">{String(p.body)}</p>
      <SourceRefs refs={p.source_refs} />
    </article>
  );
}
