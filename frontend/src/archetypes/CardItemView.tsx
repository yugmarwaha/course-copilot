import type { ArchetypeRendererProps } from "./registry";
import { SourceRefs } from "./SourceRefs";
import { useState } from "react";
export function CardItemView({ payload: p }: ArchetypeRendererProps) {
  const [back, flip] = useState(false);
  return (
    <article className="entry">
      <button className="stack text-left" onClick={() => flip(!back)}>
        <small>{back ? "Answer" : "Question"} · Tap to flip</small>
        <strong>{String(back ? p.back : p.front)}</strong>
      </button>
      <SourceRefs refs={p.source_refs} />
    </article>
  );
}
