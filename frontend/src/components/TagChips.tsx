import { useState } from "react";
import { Tags, Check } from "lucide-react";

type Props = {
  tags: string[];
  vocabulary: string[];
  onChange: (tags: string[]) => void;
};
export function TagChips({ tags, vocabulary, onChange }: Props) {
  const [draft, setDraft] = useState<string[] | null>(null);
  if (!draft)
    return (
      <button
        className="taglist"
        onClick={() => setDraft([...tags])}
        aria-label="Edit tags"
      >
        <Tags />
        {tags.length ? tags.join(" · ") : "Add tags"}
      </button>
    );
  return (
    <div className="tagedit">
      <div className="row">
        {vocabulary.map((tag) => (
          <button
            key={tag}
            aria-pressed={draft.includes(tag)}
            onClick={() =>
              setDraft(
                draft.includes(tag)
                  ? draft.filter((t) => t !== tag)
                  : [...draft, tag],
              )
            }
          >
            {draft.includes(tag) && <Check />}
            {tag}
          </button>
        ))}
      </div>
      <div className="row">
        <button
          className="textlink"
          onClick={() => {
            onChange(draft);
            setDraft(null);
          }}
        >
          Apply tags
        </button>
        <button className="muted" onClick={() => setDraft(null)}>
          Cancel
        </button>
      </div>
    </div>
  );
}
