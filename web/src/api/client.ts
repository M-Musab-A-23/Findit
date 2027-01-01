export type Mode = "keyword" | "semantic" | "hybrid";

export interface Collection {
  cid: string;
  name: string;
  allowed_types: string[];
  gid: string | null;
  epoch: number;
  docs: number;
  chunks: number;
  updated_at: string;
}

export interface Location {
  slide?: number;
  sheet?: string;
  page?: number;
  line_start?: number;
  line_end?: number;
  row_start?: number;
  row_end?: number;
  paragraph?: number;
  heading_path?: string[];
}

export interface Hit {
  cid: string; did: string; version: number; chunk_id: string;
  title: string; source_label: string; format: string; published_at: string | null;
  score_kind: string; score: number; snippet: string; location: Location;
  highlights: [number, number][]; start: number; end: number;
}

export interface SearchPage {
  search_id: string; generations: Record<string, string>;
  requested_mode: Mode; effective_mode: Mode; warnings: string[];
  total: number; elapsed_ms: number; next_cursor: string | null;
  items: Hit[];
}

export interface Citation {
  id: string; cid: string; gid: string; did: string; version: number;
  chunk_id: string; title: string; location: Location; start: number; end: number; excerpt: string;
}

export interface Answer {
  state: "generated" | "source_only" | "insufficient" | "conflict" | "cancelled";
  citations: Citation[];
  claims: {text: string; citation_ids: string[]}[];
  source_count: number;
  warnings: string[];
}

export interface Job {
  job_id: string; cid: string; kind: string; state: string; phase: string; cancel_requested: boolean;
  counts: Record<"total" | "added" | "updated" | "duplicate" | "skipped" | "failed" | "cancelled" | "pending", number>;
  items?: {item_no: number; outcome: string; safe_code: string | null; did: string | null; name: string | null}[];
  warnings: string[];
}

export interface Status {
  embedding: {state: string; name: string | null; dimension: number | null; weights_bytes: number | null};
  generator: {state: string; name: string | null; weights_bytes: number | null};
  cloud: boolean;
  fallback: Mode;
}

export interface EvalRun {run_id: string; kind: string; snapshot: string; created_at: string}
export interface EvalDetail extends EvalRun {
  query_count: number;
  category: string | null;
  rows: {mode: string; ndcg10: number | null; p95_ms: number | null; status: string}[];
}

type Envelope<T> = {items: T[]; next_cursor: string | null};
let csrf = "";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

export async function request<T>(url: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !(options.body instanceof FormData)) headers.set("Content-Type", "application/json");
  if (options.method && !["GET", "HEAD"].includes(options.method) && csrf) headers.set("X-CSRF-Token", csrf);
  const send = () => fetch("/api/v1" + url, {...options, headers, credentials:"same-origin"});
  let response = await send();
  if (response.status === 204) return undefined as T;
  let data = await response.json().catch(() => null);
  // Opening Findit in a second window renews the sign-in that this window shares.
  if (response.status === 403 && data?.error?.code === "invalid_csrf" && headers.has("X-CSRF-Token")) {
    await session();
    headers.set("X-CSRF-Token", csrf);
    response = await send();
    if (response.status === 204) return undefined as T;
    data = await response.json().catch(() => null);
  }
  if (!response.ok) throw new ApiError(response.status, data?.error?.code || "unavailable",
    data?.error?.message || "This part of Findit is unavailable.");
  return data as T;
}

export async function session(ticket?: string) {
  const response = await request<{csrf:string}>("/session",
    ticket ? {method:"POST",body:JSON.stringify({ticket})} : {});
  csrf = response.csrf;
}

export const quit = () => request<{closing: boolean}>("/quit", {method: "POST", body: "{}"});

export interface LibraryDocument {
  did: string; version: number; title: string; format: string; bytes: number; added_at: string;
  duplicate_of: string | null;
}

const after = (cursor?: string | null) => cursor ? "&cursor=" + encodeURIComponent(cursor) : "";

export async function collectionList(): Promise<{items: Collection[]}> {
  const items: Collection[] = [];
  let cursor: string | null = null;
  do {
    const page: Envelope<Collection> = await request<Envelope<Collection>>("/collections?limit=50" + after(cursor));
    items.push(...page.items); cursor = page.next_cursor;
  } while (cursor);
  return {items};
}
export const jobList = (cursor?: string | null) => request<Envelope<Job>>("/jobs?limit=20" + after(cursor));
export const documentList = (cid: string, cursor?: string | null) =>
  request<Envelope<LibraryDocument>>(`/collections/${encodeURIComponent(cid)}/documents?limit=20` + after(cursor));
export const getJob = (id: string) => request<Job>("/jobs/" + encodeURIComponent(id));
export const getModels = () => request<Status>("/models");
export const getRuns = () => request<Envelope<EvalRun>>("/evaluations");

export function mutate<T>(path: string, method: "POST" | "DELETE", data?: object | FormData, revision?: string) {
  const headers = new Headers({"Idempotency-Key": crypto.randomUUID()});
  if (revision) headers.set("If-Match", '"' + revision + '"');
  const body = data instanceof FormData ? data : data ? JSON.stringify(data) : undefined;
  return request<T>(path,{method,body,headers});
}

export interface Place {
  id: string; label: string; path: string; kind: string; files: number; unread: number; hidden: boolean; custom: boolean;
  state: "waiting" | "reading" | "ready" | "missing" | "failed"; scanned_at: string | null;
}
export interface Places {state: "new" | "reading" | "ready"; items: Place[]}
export interface LocalFile {
  id: string; name: string; ext: string; size: number; modified: string; place: string; folder: string; can_open: boolean;
}
export interface LocalFolder {id: string; name: string}
export interface Listing {
  trail: LocalFolder[]; path: string; count: number; folders: LocalFolder[]; files: LocalFile[]; next: number | null;
}
export interface Found {
  total: number; places: Record<string, number>; items: LocalFile[]; next: number | null;
  folders: (LocalFolder & {place: string; path: string})[];
}
export interface NameQuery {query: string; place?: string; group?: string; modified_from?: string; offset?: number; limit?: number}

export interface Passage {text: string; highlights: [number, number][]; location: Location}
export interface Match extends LocalFile {why: ("name" | "words" | "meaning")[]; copies: number; passage: Passage | null}
export interface Matches extends Omit<Found, "items"> {items: Match[]; meaning: string; suggestion: string | null}
export interface Progress {
  read: {on: boolean; done: number; total: number; searchable: number; now: string; skipped: Record<string, number>; limited: boolean};
  meaning: {on: boolean; state: string; done: number; total: number; less_memory: boolean; free: number; needed: number};
}

const post = <T>(path: string, data: object, signal?: AbortSignal) =>
  request<T>(path, {method: "POST", body: JSON.stringify(data), signal});
export const getPlaces = () => request<Places>("/places");
export const scanPlaces = () => post<{started: boolean}>("/places/scan", {});
export const addPlace = (path: string) => post<{id: string}>("/places", {path});
export const showPlace = (id: string, shown: boolean) => post<void>(`/places/${id}/visibility`, {hidden: !shown});
export const getEntries = (place: string, folder?: string, offset = 0) =>
  request<Listing>(`/places/${place}/entries?offset=${offset}` + (folder ? "&folder=" + folder : ""));
export const getRecent = (place: string) => request<{items: LocalFile[]}>(`/places/${place}/recent`);
export const findFiles = (query: NameQuery, signal?: AbortSignal) => post<Found>("/files/search", query, signal);
export const openFile = (id: string, how: "open" | "reveal") => post<void>("/files/open", {id, how});
export const findMatches = (query: NameQuery & {look?: "all" | "contents"; meaning?: boolean}, signal?: AbortSignal) =>
  post<Matches>("/files/find", query, signal);
export const getProgress = () => request<Progress>("/files/progress");
export const chooseReading = (name: "read" | "meaning" | "less_memory", on: boolean) => post<void>("/files/settings", {name, on});
