export type Persona = {
  id: string;
  login: string;
  customer_id?: string;
  name: string;
  age: number;
  city: string;
  label: string;
  quote: string;
  situation: string;
  starters: string[];
  documents?: string[];
  document_question: string;
  guardrail_test: string;
};

export type Session = {
  token: string;
  customer: { customer_id: string; first_name: string; last_name: string };
  today?: string;
  username?: string;
};

export type Figure = {
  id: string;
  label: string;
  value: number;
  display?: string;
  unit?: string;
  kind?: string;
  source_booking_ids?: string[];
  source_document?: string | null;
  source_quote?: string | null;
  source_api?: string | null;
  parts?: { label: string; value: number; source?: string; op?: "plus" }[];
};

export type WidgetSpec = {
  type: "bar" | "line" | "table" | "kpi";
  title: string;
  labels?: string[];
  series?: { name: string; values: number[] }[];
  columns?: string[];
  rows?: (string | number)[][];
};

/* eslint-disable @typescript-eslint/no-explicit-any */
export type SpecNode = { type: string; [k: string]: any };

export type Guardrail = { id: string; label: string; layer?: string; triggered?: boolean };
export type BasedOn = { count: number; booking_ids: string[]; movements_path?: string | null };
export type ActionField = { label: string; value: string; source?: { booking_ids?: string[]; document?: string | null } | null };
export type PendingAction = {
  id: string; kind: string; title: string; fields?: ActionField[]; before?: string | null; after?: string | null;
  reversible?: boolean; note?: string; data_used?: string[]; token: string; expires_at?: string;
};

export type Trust = {
  model?: string;
  tools: string[];
  booking_ids: string[];
  documents: string[];
  web_queries: string[];
  context?: Record<string, unknown> | null;
  steps: { by: string; what: string }[];
  routing?: string | null;
  memory?: { id: string; text: string; kind: string; via: string }[];
};

export type AgentReply = {
  configured: boolean;
  text: string;
  figures: Figure[];
  spec: SpecNode | null;
  recipeId: string | null;
  legacy: WidgetSpec | null;
  basedOn: BasedOn | null;
  pending: PendingAction | null;
  guardrails: Guardrail[];
  trust: Trust;
  unverified: string[];
  ms?: number;
  advisorSuggested: boolean;
  headsUp: { text: string; ask: string } | null;
  followUp: FollowUp | null;
  nextAsks: { label: string; ask: string }[];
  product: ProductCard | null;
  offerCard: ProductCard | null;
  products: ProductCard[];
};
export type ProductCard = { id: string; name: string; tagline: string; facts: string[]; disclaimer: string; issuer: string; advisor_note?: string; text?: string; figures?: Figure[]; recipe_id?: string | null };
export type FollowUp = { id: string; text: string; chips: { label: string; offer?: string; dismiss?: boolean; remember?: string; prefill?: string; ask?: string; intent?: string; note?: string; watch?: Record<string, unknown>; act?: Record<string, unknown> }[] };

export function normalizeReply(raw: any): AgentReply {
  const r = raw ?? {};
  const w = r.widget ?? null;
  const spec: SpecNode | null = w?.spec && typeof w.spec === "object" ? w.spec : null;
  const legacy: WidgetSpec | null = w && !w.spec && w.type ? (w as WidgetSpec) : null;
  const t = r.trust ?? r.receipt ?? {};
  const toolNames = (Array.isArray(t.tools) ? t.tools : []).map((x: any) => (typeof x === "string" ? x : String(x?.name ?? ""))).filter(Boolean);
  const figures: Figure[] = Array.isArray(r.figures) ? r.figures : [];
  const bookingIds: string[] = Array.isArray(t.booking_ids) && t.booking_ids.length
    ? t.booking_ids
    : [...new Set(figures.flatMap((f) => f.source_booking_ids ?? []))];
  let basedOn: BasedOn | null = null;
  if (r.based_on && typeof r.based_on === "object") {
    const ids: string[] = Array.isArray(r.based_on.booking_ids) ? r.based_on.booking_ids : [];
    basedOn = { count: Number(r.based_on.count ?? ids.length) || ids.length, booking_ids: ids, movements_path: r.based_on.movements_path ?? null };
  } else if ((spec || legacy) && bookingIds.length) {
    basedOn = { count: bookingIds.length, booking_ids: bookingIds, movements_path: movementsPath(bookingIds) };
  }
  return {
    configured: r.configured !== false,
    text: String(r.answer ?? r.text ?? ""),
    figures,
    spec,
    recipeId: w?.recipe_id ?? r.recipe_id ?? null,
    legacy,
    basedOn,
    pending: r.pending_action && typeof r.pending_action === "object" ? r.pending_action : null,
    guardrails: Array.isArray(r.guardrails) ? r.guardrails : [],
    trust: {
      model: t.model,
      tools: toolNames,
      booking_ids: bookingIds,
      documents: Array.isArray(t.documents) ? t.documents : [],
      web_queries: Array.isArray(t.web_queries) ? t.web_queries.map((q: any) => (typeof q === "string" ? q : String(q?.query ?? ""))) : [],
      context: t.context ?? null,
      steps: Array.isArray(t.steps) ? t.steps.map((x: any) => ({ by: String(x?.by ?? ""), what: String(x?.what ?? "") })).filter((x: { what: string }) => x.what) : [],
      routing: typeof t.routing === "string" ? t.routing : null,
      memory: Array.isArray(t.memory) ? t.memory.map((m: any) => ({ id: String(m?.id ?? ""), text: String(m?.text ?? ""), kind: String(m?.kind ?? ""), via: String(m?.via ?? "") })).filter((m: { text: string }) => m.text) : [],
    },
    unverified: Array.isArray(r.unverified_numbers) ? r.unverified_numbers : [],
    followUp: r.follow_up && typeof r.follow_up === "object" && r.follow_up.id && Array.isArray(r.follow_up.chips) ? r.follow_up : null,
    nextAsks: Array.isArray(r.next_asks) ? r.next_asks.filter((a: any) => a?.label && a?.ask).slice(0, 3).map((a: any) => ({ label: String(a.label), ask: String(a.ask) })) : [],
    product: r.product && typeof r.product === "object" && r.product.id ? r.product : null,
    offerCard: r.offer_card && typeof r.offer_card === "object" && r.offer_card.id ? r.offer_card : null,
    products: Array.isArray(r.products) ? r.products.filter((p: any) => p?.id) : [],
    headsUp: r.heads_up && typeof r.heads_up.text === "string" ? { text: String(r.heads_up.text), ask: String(r.heads_up.ask ?? "") } : null,
    advisorSuggested: r.advisor_suggested === true || (Array.isArray(r.suggestions) && r.suggestions.some((s: any) => s?.kind === "advisor_handoff")),
  };
}

export const figText = (f: Figure | undefined): string => (f ? f.display ?? fmt(f.value, f.unit) : "n/a");

export type Booking = {
  booking_id: string;
  booking_date: string;
  booking_text: string;
  counterparty_name?: string;
  amount: number;
  account_name?: string;
};

export type DocItem = { id: string; filename: string; description?: string; size?: number; uploaded_at?: string };

const VISITOR_KEY = "trustroom.visitor";
let visitorCache = "";

/** One random id per browser: the server keys all room state by customer + visitor, so people sharing a demo customer stay apart. */
export function visitorId(): string {
  if (visitorCache) return visitorCache;
  try {
    visitorCache = localStorage.getItem(VISITOR_KEY) ?? "";
    if (!visitorCache) {
      visitorCache = typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `v-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
      localStorage.setItem(VISITOR_KEY, visitorCache);
    }
  } catch {
    /* storage blocked: the server-set cookie keeps the visitor */
  }
  return visitorCache;
}

export function adoptVisitor(res: Response) {
  const id = res.headers.get("X-Visitor-Id");
  if (id && !visitorCache) {
    visitorCache = id;
    try {
      localStorage.setItem(VISITOR_KEY, id);
    } catch {
      /* cookie fallback */
    }
  }
}

export function apiHeaders(token: string | null, base?: HeadersInit): Headers {
  const headers = new Headers(base);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const v = visitorId();
  if (v) headers.set("X-Visitor-Id", v);
  return headers;
}

export async function api<T>(path: string, token: string | null, init: RequestInit = {}): Promise<T> {
  const headers = apiHeaders(token, init.headers);
  const res = await fetch(path, { ...init, headers, credentials: "same-origin" });
  adoptVisitor(res);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, (data as { detail?: string }).detail ?? `HTTP ${res.status}`);
  return data as T;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export const BUSY_MESSAGE = "The bank service is busy – please try again.";

export function isBusy(e: unknown): boolean {
  const status = e instanceof ApiError ? e.status : 0;
  const msg = e instanceof Error ? e.message : String(e);
  return [502, 503, 504].includes(status) || /^HTTP 5\d\d$/.test(msg) || /Banking API (returned 5\d\d|unreachable)/.test(msg) || /Failed to fetch|NetworkError/i.test(msg);
}

export function friendlyError(e: unknown): string {
  return isBusy(e) ? BUSY_MESSAGE : String(e instanceof Error ? e.message : e);
}

export function fmt(value: number, unit?: string): string {
  const n = value.toLocaleString("de-CH", { minimumFractionDigits: unit === "count" ? 0 : 2, maximumFractionDigits: 2 });
  return !unit || unit === "count" ? n : unit === "CHF" ? `CHF ${n}` : `${n} ${unit}`;
}

export type Mode = "panel" | "fullpage" | "standalone";

export const inFrame = () => typeof window !== "undefined" && window.parent !== window;

export function movementsPath(ids: string[]): string | null {
  const bk = ids.filter((i) => /^BK-\d+$/.test(i));
  return bk.length ? `/movements?ids=${encodeURIComponent(bk.join(","))}` : null;
}

const SAFE_PATH = /^\/(dashboard|accounts|movements|payments|standing-orders|portfolio|cards|loans|settings)([/?][A-Za-z0-9_.,=&%/+~:?-]*)?$/;

export const EBANKING_ORIGIN = "https://trustli.apertool.ch";
export const ebankingUrl = (path: string) => (SAFE_PATH.test(path) ? EBANKING_ORIGIN + path : null);

export function navigateEbanking(path: string): boolean {
  if (!inFrame() || !SAFE_PATH.test(path)) return false;
  window.parent.postMessage({ protocol: "trustroom", version: 1, type: "navigate", payload: { path } }, "*");
  return true;
}

export function widgetsChanged(dashboardId: string | null) {
  if (inFrame()) window.parent.postMessage({ protocol: "trustroom", version: 1, type: "widgets-changed", payload: { dashboard_id: dashboardId } }, "*");
}

export type EbankingContext = { page?: string; path?: string; account?: string | null } | null;
let ctx: EbankingContext = null;
export const setEbankingContext = (c: EbankingContext) => { ctx = c; };
export const getEbankingContext = () => ctx;

export type DocField = { name: string; value: string; display?: string; evidence?: string | null; verified?: boolean | null };
export type DocMatch = { status?: string; booking_ids?: string[]; difference?: string | number | null; scheduled_due_date?: string | null };
export type DocResult = {
  id?: string; title?: string; docType?: string; confidence?: number;
  fields: DocField[]; match?: DocMatch | null; suggestions: string[]; duplicateOf?: string | null;
  text?: string; note?: string;
};

export function normalizeDoc(d: any): DocResult {
  const x = d ?? {};
  const id = x.doc_id ?? x.document?.id;
  const fields: DocField[] = (Array.isArray(x.fields) ? x.fields : []).map((f: any) => ({
    name: String(f.name ?? f.label ?? ""),
    value: String(f.value ?? ""),
    display: f.display != null ? String(f.display) : undefined,
    evidence: f.evidence ?? null,
    verified: typeof f.verified === "boolean" ? f.verified : null,
  }));
  return {
    id: id != null ? String(id) : undefined,
    title: x.title ?? undefined,
    docType: x.doc_type ?? undefined,
    confidence: typeof x.confidence === "number" ? x.confidence : undefined,
    fields,
    match: x.match && typeof x.match === "object" ? x.match : null,
    suggestions: (Array.isArray(x.suggestions) ? x.suggestions : []).map((s: any) => (typeof s === "string" ? s : String(s?.question ?? s?.label ?? ""))).filter(Boolean),
    duplicateOf: x.duplicate_of ?? null,
    text: x.text,
    note: x.ocr?.ok === false ? x.ocr?.note ?? "Text recognition failed." : undefined,
  };
}

const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function humanDates(s: string | undefined | null): string {
  return String(s ?? "").replace(/(\d{4})-(\d{2})-(\d{2})/g, (m, y, mo, d) => (+mo >= 1 && +mo <= 12 ? `${+d} ${MON[+mo - 1]} ${y}` : m));
}

export function cleanText(s: string | undefined | null): string {
  return String(s ?? "")
    .replace(/\bsha-?\d*:?\s*[0-9a-f]{8,}\b/gi, "")
    .replace(/\b[0-9a-f]{24,}\b/gi, "")
    .replace(/\s*[-:;,]\s*$/, "")
    .replace(/\s{2,}/g, " ")
    .trim();
}
