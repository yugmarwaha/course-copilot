// Pure helpers for the Cheat Sheet page: entries, the size meter, ordering,
// plain-text export, and the pins kept in localStorage.
// Design: docs/decisions/ADR-0009-cheat-sheet.md
import type { OutputItem, SourceRef } from "./api";

// One page holds 70 lines of about 95 characters.
export const LINES_PER_PAGE = 70;
export const CHARS_PER_LINE = 95;

export interface Exam {
  title: string;
  date: string;
  items_used: number;
  undated_items: number;
}

export interface Entry {
  // First source item id plus its excerpt. It stays the same when the agent
  // runs again, so a pin survives a new run.
  key: string;
  heading: string;
  body: string;
  kind: string;
  refs: SourceRef[];
}

export function entryKey(refs: SourceRef[]): string {
  const first = refs[0];
  return first ? `${first.resource_item_id}:${first.excerpt ?? ""}` : "";
}

/** Entries in output order. A repeated key keeps the first entry. */
export function entriesFromItems(items: OutputItem[]): Entry[] {
  const seen = new Set<string>();
  const entries: Entry[] = [];
  for (const item of [...items].sort((a, b) => a.position - b.position)) {
    const refs = item.payload.source_refs ?? [];
    const key = entryKey(refs);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    entries.push({
      key,
      heading: String(item.payload.heading ?? ""),
      body: String(item.payload.body ?? ""),
      kind: String(item.payload.kind ?? "fact"),
      refs,
    });
  }
  return entries;
}

export function examFromItems(items: OutputItem[]): Exam | null {
  const exam = items[0]?.payload.exam as Exam | undefined;
  return exam && typeof exam.title === "string" ? exam : null;
}

export function entryLines(entry: Entry): number {
  return Math.max(1, Math.ceil((entry.heading.length + entry.body.length) / CHARS_PER_LINE));
}

export function sheetLines(entries: Entry[]): number {
  return entries.reduce((total, entry) => total + entryLines(entry), 0);
}

/** A new list with the item at `from` moved to `to`. Out-of-range indexes change nothing. */
export function reorder<T>(list: T[], from: number, to: number): T[] {
  if (from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) {
    return list;
  }
  const next = [...list];
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  return next;
}

/**
 * Moves the shown entry at `from` to the place of the shown entry at `to`.
 * The indexes count shown entries only. `pinned` can also hold keys whose
 * entry is gone after a re-run, so it is searched by key, not by index.
 */
export function reorderPinned(pinned: string[], shown: Entry[], from: number, to: number): string[] {
  const fromKey = shown[from]?.key;
  const toKey = shown[to]?.key;
  if (fromKey === undefined || toKey === undefined) return pinned;
  return reorder(pinned, pinned.indexOf(fromKey), pinned.indexOf(toKey));
}

/** The pinned entries in pin order. A key with no entry any more is skipped. */
export function pinnedEntries(entries: Entry[], pinnedKeys: string[]): Entry[] {
  const byKey = new Map(entries.map((e) => [e.key, e]));
  return pinnedKeys.flatMap((key) => {
    const entry = byKey.get(key);
    return entry ? [entry] : [];
  });
}

export function sheetText(entries: Entry[]): string {
  return entries.map((e) => `${e.heading}: ${e.body}`).join("\n");
}

export function storageKey(exam: Exam | null): string {
  return `cheat-sheet:${exam ? `${exam.title}|${exam.date}` : "unknown"}`;
}

// Browsers can block localStorage (private windows, site settings), so every
// access is wrapped. The page still works without it, but pins are not kept.
export function loadPins(key: string): string[] {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(key) ?? "[]");
    return Array.isArray(parsed) ? parsed.filter((k): k is string => typeof k === "string") : [];
  } catch {
    return [];
  }
}

export function savePins(key: string, pinned: string[]): void {
  try {
    localStorage.setItem(key, JSON.stringify(pinned));
  } catch {
    // storage unavailable; pins last for this visit only
  }
}
