import type { ArchetypeRendererProps } from "./registry";
import { SourceRefs } from "./SourceRefs";
import { useState } from "react";
export function QaItemView({ payload: p }: ArchetypeRendererProps) {
  const [answer, reveal] = useState(false);
  return (
    <article className="entry">
      <h3>{String(p.question)}</h3>
      <ol className="choices">
        {(p.choices as string[]).map((c, i) => (
          <li
            key={i}
            data-state={answer && p.correct_index === i ? "right" : ""}
          >
            {c}
          </li>
        ))}
      </ol>
      <button className="textlink" onClick={() => reveal(!answer)}>
        {answer ? "Hide answer" : "Reveal answer"}
      </button>
      <SourceRefs refs={p.source_refs} />
    </article>
  );
}
