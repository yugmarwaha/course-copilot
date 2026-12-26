// API client + shared types (mirrors backend/app/schemas/api.py)

export interface SourceRef {
  resource_item_id: number;
  excerpt?: string;
  evidence?: Record<string, unknown>;
}

// Archetype payloads all carry source_refs plus their own fields; extra
// fields (like status_item's optional `state`) are allowed by design.
export interface ItemPayload {
  source_refs: SourceRef[];
  [key: string]: unknown;
}

export interface OutputItem {
  id: number;
  archetype: string;
  position: number;
  payload: ItemPayload;
  verification_status: string;
  verifier_note: string | null;
}

export interface Manifest {
  agent_id: string;
  display_name: string;
  description: string;
  required_resource_tags: string[];
  optional_upstream_agents: string[];
  output_archetype: string;
  trigger: string;
  cacheable: boolean;
  dashboard_widget: boolean;
  tools: string[];
}

export interface AgentRun {
  id: number;
  agent_id: string;
  status: string;
  trigger: string;
  from_cache: boolean;
  reused_run_id: number | null;
  verification_summary: {
    items_total: number;
    items_dropped: number;
    notes: string[];
  } | null;
  error: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface AgentOutput {
  run: AgentRun | null;
  items: OutputItem[];
}

export interface DashboardCard {
  manifest: Manifest;
  run: AgentRun | null;
  items: OutputItem[];
  stale: boolean;
}

export interface Agent {
  manifest: Manifest;
  latest_run: AgentRun | null;
  stale: boolean;
}

export interface ToolCall {
  id: number;
  step: number;
  name: string;
  args: Record<string, unknown>;
  // ok | not_allowed | refused | error
  status: string;
  result_preview: string;
  created_at: string;
}

export interface ResourceItem {
  id: number;
  path: string;
  title: string;
  tags: string[];
  meta: Record<string, unknown>;
  content_preview: string;
}

export interface Resource {
  id: number;
  kind: string;
  locator: string;
  title: string;
  discovered_from_id: number | null;
  credential_ref: string | null;
  ingest_status: string;
  ingest_error: string | null;
  created_at: string;
  items: ResourceItem[];
}

export interface CostSummary {
  total_cost_usd: number;
  total_calls: number;
  by_purpose: Record<string, number>;
  by_agent: {
    agent_id: string;
    calls: number;
    input_tokens: number;
    output_tokens: number;
    cost_usd: number;
  }[];
  runs_requested: number;
  runs_from_cache: number;
}

export interface ResourceItemFull {
  id: number;
  resource_id: number;
  title: string;
  path: string;
  locator: string;
  kind: string;
  tags: string[];
  meta: Record<string, unknown>;
  content: string;
}

export interface CredentialStatus {
  credential_ref: string;
  saved: boolean;
}

export interface QuizQuestion {
  id: number;
  position: number;
  question: string;
  choices: string[];
  topic: string;
}

export interface QuizAttemptBase {
  id: number;
  raw_request: string;
  scope: string;
  requested_count: number;
  verified_count: number;
  // requested_count - verified_count: questions that failed verification are
  // not replaced, so the quiz is shorter than asked.
  shortfall: number;
  dropped_notes: string[];
  // Set when the student asked for more questions than a quiz allows.
  count_note: string | null;
  completed: boolean;
  score: number | null;
  total: number;
  created_at: string;
  completed_at: string | null;
}

// Before submit: no answers, no sources.
export interface QuizAttempt extends QuizAttemptBase {
  questions: QuizQuestion[];
}

export interface QuizSource {
  resource_item_id: number;
  excerpt: string | null;
  title: string | null;
}

export interface QuizReviewQuestion extends QuizQuestion {
  correct_index: number;
  student_answer_index: number | null;
  is_correct: boolean;
  source_refs: QuizSource[];
}

export interface QuizReview extends QuizAttemptBase {
  questions: QuizReviewQuestion[];
}

export interface QuizAttemptSummary {
  id: number;
  raw_request: string;
  scope: string;
  score: number | null;
  total: number;
  created_at: string;
  completed_at: string | null;
}

// Each browser document owns one course, including asynchronous callbacks.
// A course switch is a real navigation, so tabs and queued requests stay isolated.
export const courseId = Number(
  location.pathname.match(/^\/c\/(\d+)(?:\/|$)/)?.[1] ||
    localStorage.getItem("course") ||
    1,
);
export const courseHeaders = { "X-Course-Id": String(courseId) };
// Only share identical in-flight reads within this course document. A completed
// write must never join a read that started before it.
const pending = new Map<string, Promise<unknown>>();
const snapshots = new Map<string, { tag: string; data: unknown }>();
const conditional = new Set([
  "/api/overview?compact=true",
  "/api/study?compact=true",
  "/api/resources",
  "/api/agents",
  "/api/cards",
  "/api/quiz/attempts",
]);

export function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (init) return perform<T>(path, init);
  const current = pending.get(path);
  if (current) return current as Promise<T>;
  const read = perform<T>(path).finally(() => {
    if (pending.get(path) === read) pending.delete(path);
  });
  pending.set(path, read);
  return read;
}

async function perform<T>(path: string, init?: RequestInit): Promise<T> {
  const previous = !init ? snapshots.get(path) : undefined;
  const response = await fetch(path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(previous ? { "If-None-Match": previous.tag } : {}),
      ...init?.headers,
      ...courseHeaders,
    },
  });
  if (response.status === 304 && previous) return previous.data as T;
  if (!response.ok) {
    const body = await response.text();
    throw new Error(`${response.status} ${response.statusText}: ${body}`);
  }
  if (init?.method && init.method !== "GET") pending.clear();
  if (response.status === 204) return undefined as T;
  const data = (await response.json()) as T;
  const tag = response.headers.get("ETag");
  if (
    !init &&
    tag &&
    conditional.has(path) &&
    Number(response.headers.get("Content-Length")) <= 2_000_000
  )
    snapshots.set(path, { tag, data });
  return data;
}

/** The backend's `detail` text if the error carries one, else the message. */
export function errorDetail(e: unknown): string {
  const message = e instanceof Error ? e.message : String(e);
  const start = message.indexOf("{");
  if (start >= 0) {
    try {
      const body = JSON.parse(message.slice(start));
      if (typeof body.detail === "string") return body.detail;
    } catch {
      // not JSON; fall through
    }
  }
  return message;
}

export const api = {
  tags: () => request<string[]>("/api/tags"),
  resources: () => request<Resource[]>("/api/resources"),
  createResource: (body: {
    kind: string;
    locator: string;
    title?: string;
    credential_ref?: string;
  }) =>
    request<Resource>("/api/resources", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  // File-picker path: uploads picked files (or a whole picked folder) and
  // registers them as one `file` resource.
  uploadResource: async (files: File[], title: string) => {
    const form = new FormData();
    for (const file of files) form.append("files", file);
    form.append(
      "relative_paths",
      JSON.stringify(
        files.map(
          (f) =>
            (f as File & { webkitRelativePath?: string }).webkitRelativePath ||
            f.name,
        ),
      ),
    );
    form.append("title", title);
    const response = await fetch("/api/resources/upload", {
      method: "POST",
      body: form,
      headers: courseHeaders,
    });
    if (!response.ok) {
      throw new Error(
        `${response.status} ${response.statusText}: ${await response.text()}`,
      );
    }
    pending.clear();
    return response.json() as Promise<Resource>;
  },
  deleteResource: (id: number) =>
    request<void>(`/api/resources/${id}`, { method: "DELETE" }),
  reingestResource: (id: number) =>
    request<Resource>(`/api/resources/${id}/reingest`, { method: "POST" }),
  bulkUpdateTags: (resourceId: number, pathPrefix: string, tags: string[]) =>
    request<Resource>(`/api/resources/${resourceId}/bulk-tags`, {
      method: "PUT",
      body: JSON.stringify({ path_prefix: pathPrefix, tags }),
    }),
  updateItemTags: (itemId: number, tags: string[]) =>
    request<ResourceItem>(`/api/resource-items/${itemId}/tags`, {
      method: "PUT",
      body: JSON.stringify({ tags }),
    }),
  resourceItem: (id: number) =>
    request<ResourceItemFull>(`/api/resource-items/${id}`),
  dashboard: () => request<DashboardCard[]>("/api/dashboard"),
  triggerRun: (
    agentId: string,
    payload?: Record<string, unknown>,
    force = false,
  ) =>
    request<AgentRun>(`/api/agents/${agentId}/runs`, {
      method: "POST",
      body: JSON.stringify({ payload: payload ?? null, force }),
    }),
  agents: () => request<Agent[]>("/api/agents"),
  runToolCalls: (runId: number) =>
    request<ToolCall[]>(`/api/runs/${runId}/tool-calls`),
  run: (runId: number) => request<AgentRun>(`/api/runs/${runId}`),
  // The latest verified output of an agent, resolving cache-hit runs.
  agentOutput: (agentId: string) =>
    request<AgentOutput>(`/api/agents/${agentId}/output`),
  // Quiz attempts. correct_index and sources arrive only in a review.
  startQuizAttempt: (runId: number) =>
    request<QuizAttempt>("/api/quiz/attempts", {
      method: "POST",
      body: JSON.stringify({ run_id: runId }),
    }),
  quizAttempts: () => request<QuizAttemptSummary[]>("/api/quiz/attempts"),
  quizAttempt: (id: number) => request<QuizAttempt>(`/api/quiz/attempts/${id}`),
  submitQuiz: (
    id: number,
    answers: { question_id: number; answer_index: number | null }[],
  ) =>
    request<QuizReview>(`/api/quiz/attempts/${id}/submit`, {
      method: "POST",
      body: JSON.stringify({ answers }),
    }),
  quizReview: (id: number) =>
    request<QuizReview>(`/api/quiz/attempts/${id}/review`),
  costs: () => request<CostSummary>("/api/costs/summary"),
  // The token goes in the body, never the URL, and no endpoint returns it.
  credentialStatus: (ref: string) =>
    request<CredentialStatus>(`/api/credentials/${ref}`),
  saveCredential: (ref: string, token: string) =>
    request<void>(`/api/credentials/${ref}`, {
      method: "PUT",
      body: JSON.stringify({ token }),
    }),
};
