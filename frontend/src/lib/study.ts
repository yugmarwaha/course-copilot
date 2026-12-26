import { useCallback, useEffect, useRef, useState } from "react";
import { courseHeaders, request, errorDetail, type SourceRef } from "./api";
export type Course = { id: number; name: string; color: string };
export type Task = {
  id: number;
  title: string;
  day: string | null;
  minutes: number;
  done: boolean;
  origin: string;
  due_at: string | null;
};
export type Card = {
  id: number;
  front: string;
  back: string;
  due: string;
  reviews: number;
  interval_days: number;
};
export type Turn = {
  id: number;
  question: string;
  answer: string;
  sources: (SourceRef & { title: string })[];
};
export type Study = {
  reviews_by_day: Record<string, number>;
  tasks: Task[];
  deadlines: { id: number; day: string; title: string }[];
  topics: { topic: string; correct: number; total: number }[];
  resources: number;
};
export const today = () => {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 10);
};
export const dayText = (s: string) =>
  new Date(s + "T12:00:00").toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
  });
export const send = <T = unknown>(
  path: string,
  data?: unknown,
  method = "POST",
) => request<T>("/api/" + path, { method, body: JSON.stringify(data) });
const loadStudy = () => request<Study>("/api/study?compact=true");
export function useStudy(load: () => Promise<Study> = loadStudy) {
  const [data, setData] = useState<Study>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const latest = useRef(0);
  const refresh = useCallback(async () => {
    const version = ++latest.current;
    const next = await load();
    if (version === latest.current) setData(next);
  }, [load]);
  useEffect(() => {
    refresh().catch((e) => setError(errorDetail(e)));
  }, [refresh]);
  async function act(work: () => Promise<unknown>) {
    setError("");
    setBusy(true);
    try {
      await work();
      await refresh();
      return true;
    } catch (e) {
      setError(errorDetail(e));
      return false;
    } finally {
      setBusy(false);
    }
  }
  return { data, error, act, refresh, busy };
}
export async function calendar() {
  const res = await fetch("/api/calendar.ics", { headers: courseHeaders });
  if (!res.ok) throw Error("Calendar export failed");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await res.blob());
  a.download = "course-" + courseHeaders["X-Course-Id"] + ".ics";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
