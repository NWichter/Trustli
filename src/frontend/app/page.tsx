"use client";

/* eslint-disable @typescript-eslint/no-explicit-any */
import { FormEvent, Fragment, ReactNode, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ActionSheet, kindLabel, normalizeLog, type ActionState, type LogEntry } from "./actions";
import { MemorySection, useFacts } from "./memory";
import { InsightsBlock, type InsightKind } from "./insights";
import { ProfileFlow, ProfileSection, useProfile } from "./onboarding";
import { EvidenceSheet, Icon, LegacyChart, Receipt, type Evidence } from "./components";
import { BuildSheet, BuiltButton, type BuiltTarget } from "./built";
import { DocCard, type Upload } from "./docs";
import { Samples, type Sample, type Variant } from "./samples";
import { ProductCards } from "./products";
import { Gen, collectSliders, hasChart, type GenCtx } from "./genui";
import { ASSISTANT_COLORS, TrustBot, assistantVars, colorOf, type BotState } from "./trustbot";
import {
  api, apiHeaders, visitorId, cleanText, figText, friendlyError, getEbankingContext, inFrame, isBusy, navigateEbanking, normalizeDoc, normalizeReply, setEbankingContext,
  type AgentReply, type DocItem, type FollowUp, type Figure, type Mode, type PendingAction, type Persona, type Session, type SpecNode, type WidgetSpec,
} from "./lib";
import { PERSONAS } from "./personas";
import { MicButton } from "./voice";
import { GoalsPanel, WatchesPanel } from "./panels";
import { hasGoal } from "./goal";
import { HowSteps } from "./howsteps";
import { pickedView } from "./charts";
import { DEMO, DemoReminder, startDemo, useDemoControl, type DemoReminderData } from "./demo";

type Msg = { role: "user" | "assistant"; content: string; reply?: AgentReply; error?: boolean; retry?: { text: string; opts: AskOpts }; local?: boolean; insights?: boolean; question?: string; picks?: ("upload" | "photo")[] };
type Pin = { title: string; widget: WidgetSpec };
const LEAVES_LETTER = /\b(save|saving|spend|spent|spending|goal|stores?|shops?|grocer\w*|budget|next month|plan|casino|buy|afford|dashboard|chart|this month|last month)\b/i;
type ChatItem = { id: string; title: string; updated: number; count: number };
const newChatId = () => "C-" + Array.from(crypto.getRandomValues(new Uint8Array(4)), (b) => b.toString(16).padStart(2, "0")).join("");
type AskOpts = { intent?: string; recipe_id?: string; context?: Record<string, string>; document_id?: string };
type DashWidget = { id: string; title: string; recipeId: string };
type Dash = { id: string; name: string; widgets: number; isDefault: boolean; hasAlerts: boolean; built: DashWidget[] };

const INSIGHT_ASK = /what('s| has| have)? (has |have )?changed|anything (unusual|odd|strange|new|i should know)|unusual (spending|payment|booking|activity)|how (are|is) my goals?|my goals\b|goal progress|was hat sich ge(ä|ae)ndert|ungew(ö|oe)hnlich|meine ziele/i;
const OPT_IN = /(every|each|whenever|jedes|immer)\b.{0,30}(time|visit|login|come|open|enter|mal|komm|öffne)/i;
const WANTS_CHART = /\b(chart|graph|plot|picture|visual\w*|diagram\w*|grafik|balken|kurve|refine|donut|pie|stacked)\b/i;

const STARTERS: { id: string; label: string }[] = [
  { id: "month", label: "Will my money last this month?" },
  { id: "where", label: "Where does my money go?" },
  { id: "goal", label: "Help me save for something" },
];
const START_ASK = "What’s on your mind? Ask me anything – or start with:";

function hasPlanner(n: SpecNode | null | undefined): boolean {
  return !!n && typeof n === "object" && (n.type === "planner" || (Array.isArray(n.children) && n.children.some((c: SpecNode) => hasPlanner(c))));
}

function hasFootnote(r: AgentReply): boolean {
  return /\[F\d+\]/.test(r.text) && r.figures.some((f) => (f.source_booking_ids?.length ?? 0) > 0 || !!f.source_document);
}

function SwissCross({ size = 14 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" aria-hidden="true" focusable="false">
      <rect width="16" height="16" rx="2" fill="#d52b1e" />
      <path d="M6.6 3.2h2.8v3.4h3.4v2.8H9.4v3.4H6.6V9.4H3.2V6.6h3.4z" fill="#fff" />
    </svg>
  );
}

function builtWidgets(ws: any): DashWidget[] {
  return (Array.isArray(ws) ? ws : []).flatMap((w: any) => {
    const m = String(w?.custom?.refresh?.url ?? "").match(/\/api\/widgets\/(alerts|R-[A-Za-z0-9_.%-]+)(?:[?/]|$)/);
    return m ? [{ id: String(w.id ?? m[1]), title: String(w.title ?? "TrustRoom widget"), recipeId: decodeURIComponent(m[1]) }] : [];
  });
}

function useMedia(query: string): boolean {
  const [on, setOn] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia(query);
    setOn(mq.matches);
    const f = () => setOn(mq.matches);
    mq.addEventListener("change", f);
    return () => mq.removeEventListener("change", f);
  }, [query]);
  return on;
}

function readMode(): Mode {
  if (typeof window === "undefined") return "standalone";
  const m = new URLSearchParams(window.location.search).get("mode");
  if (m === "panel" || m === "fullpage") return m;
  return inFrame() ? "panel" : "standalone";
}

export default function Home() {
  const [personas, setPersonas] = useState<Persona[]>(PERSONAS);
  const [session, setSession] = useState<Session | null>(null);
  const [mode, setMode] = useState<Mode>("standalone");
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  useDemoControl();

  useEffect(() => {
    const m = readMode();
    setMode(m);
    document.documentElement.dataset.theme = m === "standalone" ? "" : "ebanking";
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = mode === "standalone" ? "" : "ebanking";
  }, [mode]);

  useEffect(() => {
    api<Persona[]>("/api/personas", null).then((p) => Array.isArray(p) && p.length && setPersonas(p)).catch(() => {});
    if (window.parent !== window) {
      const onMsg = (e: MessageEvent) => {
        const d = e.data;
        if (d?.protocol === "trustroom" && d.type === "context" && d.payload?.access_token) {
          if (d.payload.mode === "panel" || d.payload.mode === "fullpage") setMode(d.payload.mode);
          setEbankingContext({ page: d.payload.page?.id, path: d.payload.page?.path, account: d.payload.account?.account_id ?? null });
          const c = d.payload.customer;
          setSession({
            token: d.payload.access_token,
            customer: c ?? { customer_id: "", first_name: "Customer", last_name: "" },
            today: d.payload.today,
            username: String(c?.first_name ?? "").toLowerCase() || "iframe",
          });
        }
      };
      window.addEventListener("message", onMsg);
      window.parent.postMessage({ protocol: "trustroom", version: 1, type: "ready", payload: {} }, "*");
      return () => window.removeEventListener("message", onMsg);
    }
  }, []);

  async function login(p: Persona) {
    setBusy(p.login); setErr("");
    try {
      const s = await api<Session>("/api/session", null, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: p.login }),
      });
      setSession({ ...s, username: p.login });
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e));
    } finally { setBusy(""); }
  }

  if (!session) {
    return (
      <div className="page">
        <header className="top"><h1>TrustRoom</h1><span className="muted small">Your own AI space in e-banking</span></header>
        <main className="picker">
          <h2>Choose a customer</h2>
          <p className="muted">Demo customers with fictitious data. Everything you do stays in this environment.</p>
          {err && <p className="warn">{err}</p>}
          <div className="persona-grid">
            {personas.map((p) => (
              <button key={p.login} className="persona" onClick={() => login(p)} disabled={!!busy}>
                <span className="row">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={`/personas/avatar-${p.login}.svg`} alt="" className="avatar" />
                  <span className="grow"><strong>{p.name}</strong><br /><span className="small muted">{p.age} / {p.city}</span><br /><span className="pill">{p.label}</span></span>
                </span>
                <span className="quote">{p.quote}</span>
                <span className="muted small">{p.situation}</span>
                <span className="muted small">{p.documents?.length ?? 0} sample documents</span>
                {busy === p.login && <span className="small">Signing in...</span>}
              </button>
            ))}
          </div>
        </main>
        <Footer />
      </div>
    );
  }
  const persona = personas.find((p) => p.login === session.username) ?? personas[0];
  return <Room session={session} persona={persona} mode={mode} onLogout={() => setSession(null)} />;
}

function Room({ session, persona, mode, onLogout }: { session: Session; persona: Persona; mode: Mode; onLogout: () => void }) {
  const token = session.token;
  const embedded = mode !== "standalone";
  const pinKey = `trustroom.pins.${session.username}`;
  const [drawer, setDrawer] = useState(false);
  const [sec, setSec] = useState<"docs" | "dash">("docs");
  const [attach, setAttach] = useState(false);
  const [sideMsg, setSideMsg] = useState<number | null>(null);
  const [sideEl, setSideEl] = useState<HTMLElement | null>(null);
  const [unlocking, setUnlocking] = useState(false);
  const [landing, setLanding] = useState(false);
  const [fresh, setFresh] = useState(false);
  const returning = useRef<boolean | null>(null);
  const flyFrom = useRef<{ x: number; y: number; w: number } | null>(null);
  const unlockedOnce = useRef(false);
  const wide = useMedia("(min-width: 1100px)");
  const narrow = useMedia("(max-width: 520px)");
  const [settings, setSettings] = useState(false);
  const [panel, setPanel] = useState<"" | "watches" | "goals" | "chats">("");
  const [chatId, setChatId] = useState(newChatId);
  const [chats, setChats] = useState<ChatItem[]>([]);
  const [delChat, setDelChat] = useState("");
  const [toast, setToast] = useState<{ text: string } | null>(null);
  const [glow, setGlow] = useState("");
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const glowTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const newWidget = useRef("");
  const [docs, setDocs] = useState<DocItem[]>([]);
  const [upload, setUpload] = useState<Upload | null>(null);
  const [uploadAt, setUploadAt] = useState(0);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [refineRid, setRefineRid] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [demoKick, setDemoKick] = useState(0);
  const demoDoc = useRef<string | null>(null);
  const [docId, setDocId] = useState<string | null>(null);
  const [ev, setEv] = useState<Evidence | null>(null);
  const [pins, setPins] = useState<Pin[]>([]);
  const [pa, setPa] = useState<PendingAction | null>(null);
  const [states, setStates] = useState<Record<string, ActionState>>({});
  const [log, setLog] = useState<LogEntry[] | null>(null);
  const [dashes, setDashes] = useState<Dash[] | null>(null);
  const [built, setBuilt] = useState<BuiltTarget | null>(null);
  const [demo, setDemo] = useState(false);
  const [resetStep, setResetStep] = useState<"idle" | "confirm" | "busy">("idle");
  const [resetErr, setResetErr] = useState("");
  const [demoDelay, setDemoDelay] = useState(90);
  const [demoStarting, setDemoStarting] = useState(false);
  useEffect(() => {
    const v = Number(new URLSearchParams(window.location.search).get("demo_delay"));
    if (v >= 5 && v <= 900) setDemoDelay(v);
  }, []);
  const prof = useProfile(token);
  const [onb, setOnb] = useState<"" | "edit">("");
  const [insVersion, setInsVersion] = useState(0);
  const [phase, setPhase] = useState<BotState | null>(null);
  const [hintAt, setHintAt] = useState<number | null>(null);
  const [skipped, setSkipped] = useState<Set<string>>(new Set());
  const [offerAns, setOfferAns] = useState<Record<number, "yes" | "no">>({});
  const [knowsOpen, setKnowsOpen] = useState(true);
  const [stageAsk, setStageAsk] = useState(false);
  const phaseTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const flash = (s: BotState, ms: number) => {
    if (phaseTimer.current) clearTimeout(phaseTimer.current);
    setPhase(s);
    phaseTimer.current = setTimeout(() => setPhase(null), ms);
  };
  useEffect(() => () => { if (phaseTimer.current) clearTimeout(phaseTimer.current); }, []);
  const knowsKey = `trustroom.knows.${session.username}`;
  useEffect(() => {
    try { setKnowsOpen(localStorage.getItem(knowsKey) !== "closed"); } catch { /* storage unavailable */ }
  }, [knowsKey]);
  const toggleKnows = () => {
    setKnowsOpen((o) => {
      try { localStorage.setItem(knowsKey, o ? "closed" : "open"); } catch { /* storage unavailable */ }
      return !o;
    });
  };
  const seenHint = useRef(true);
  useEffect(() => { if (prof.profile) seenHint.current = prof.profile.seen.includes("trust_hint"); }, [prof.profile]);
  const facts = useFacts(token, log);
  const endRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const photoRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    try { setPins(JSON.parse(localStorage.getItem(pinKey) ?? "[]")); } catch { setPins([]); }
  }, [pinKey]);
  const savePins = (p: Pin[]) => {
    setPins(p);
    try { localStorage.setItem(pinKey, JSON.stringify(p)); } catch { /* storage unavailable */ }
  };

  const loadDocs = useCallback(() => {
    api<{ items: DocItem[] }>("/api/documents", token).then((d) => setDocs(d.items ?? [])).catch(() => {});
  }, [token]);
  useEffect(loadDocs, [loadDocs]);

  const loadLog = useCallback(() => {
    api<unknown>("/api/actions", token).then((d) => setLog(normalizeLog(d))).catch(() => setLog([]));
  }, [token]);
  const loadDashes = useCallback((): Promise<Dash[]> => {
    return api<any>("/api/dashboards", token).then((d) => {
      const list: any[] = Array.isArray(d) ? d : Array.isArray(d?.items) ? d.items : Array.isArray(d?.dashboards) ? d.dashboards : [];
      const parsed: Dash[] = list.map((x) => ({
        id: String(x.dashboard_id ?? x.id ?? ""), name: String(x.name ?? x.title ?? "Dashboard"),
        widgets: Array.isArray(x.widgets) ? x.widgets.length : Number(x.widget_count ?? 0),
        isDefault: !!(x.is_default ?? x.default),
        built: builtWidgets(x.widgets),
        hasAlerts: Array.isArray(x.widgets) && x.widgets.some((w: any) => String(w?.custom?.refresh?.url ?? "").includes("/api/widgets/alerts")),
      })).filter((x) => x.id);
      setDashes(parsed);
      return parsed;
    }).catch(() => { setDashes([]); return [] as Dash[]; });
  }, [token]);
  useEffect(() => { loadLog(); loadDashes(); }, [loadLog, loadDashes]);
  useEffect(() => {
    api<{ demo?: boolean }>("/api/health", null).then((h) => setDemo(h.demo === true)).catch(() => {});
  }, []);
  const resetDemo = () => {
    setResetStep("busy");
    setResetErr("");
    api("/api/demo/reset", null, { method: "POST" })
      .then(() => api("/api/profile", token, { method: "DELETE" }).catch(() => {}))
      .then(() => {
        setMsgs([]); setPa(null); setStates({}); setUpload(null); setDocId(null); setEv(null); setPins([]);
        setHintAt(null); setSkipped(new Set()); setSideMsg(null); prof.reload(); setInsVersion((v) => v + 1);
        try { localStorage.removeItem(knowsKey); } catch { /* storage unavailable */ }
        try { localStorage.removeItem(pinKey); } catch { /* storage unavailable */ }
        setLog(null); setDashes(null);
        loadDocs(); loadLog(); loadDashes();
        setResetStep("idle");
        setSettings(false); setPanel(""); setDrawer(false);
        requestAnimationFrame(() => logRef.current?.scrollTo({ top: 0 }));
      })
      .catch((e: Error) => { setResetErr(e.message); setResetStep("idle"); });
  };
  const startDemoHere = () => {
    setDemoStarting(true); setResetErr("");
    startDemo(demoDelay)
      .then((r) => {
        if (inFrame()) window.parent.postMessage({ protocol: DEMO, type: "started", payload: r }, "*");
        else window.location.reload();
      })
      .catch((e: Error) => { setResetErr(e.message); setDemoStarting(false); });
  };
  async function prepareDemoPayment() {
    const d = await api<{ pending_action: PendingAction }>("/api/demo/reminder/prepare", token, { method: "POST" });
    const pend = d.pending_action;
    const reply = normalizeReply({
      answer: "I prepared the payment from the verified fields of the reminder letter. Please review the card and confirm. Nothing is paid by me; the form opens prefilled.",
      pending_action: pend,
      trust: { steps: [{ by: "code", what: "Reminder found in your upcoming payments; payment fields read from the letter" }] },
    });
    setMsgs((m) => [...m, { role: "assistant", content: reply.text, reply, local: true }]);
    setPa(pend); setStates((x) => ({ ...x, [pend.id]: "pending" }));
    loadDocs();
  }
  const showDemoLetter = async (r: DemoReminderData) => {
    if (!r.letter_sample) return;
    try {
      const res = await fetch(`/api/samples/${r.letter_sample}/use?variant=pdf`, { method: "POST", headers: apiHeaders(token) });
      const d: any = await res.json().catch(() => ({}));
      const id = normalizeDoc(d).id;
      if (!res.ok || !id) return;
      setDocId(id);
      demoDoc.current = id;
      loadDocs();
      ask("Explain this letter?", { document_id: id });
    } catch { /* the card stays; she can try again */ }
  };
  const logRef = useRef<HTMLDivElement>(null);
  const seenLen = useRef(0);
  const seenDoc = useRef(false);
  useEffect(() => {
    const log = logRef.current;
    if (landing || !log) return;
    const grew = msgs.length > seenLen.current;
    seenLen.current = msgs.length;
    const docDone = !!upload?.result && !seenDoc.current;
    seenDoc.current = !!upload?.result;
    const target = busy ? null
      : docDone ? log.querySelector<HTMLElement>(".doccard")
      : grew && msgs[msgs.length - 1]?.role === "assistant" ? log.querySelector<HTMLElement>(`[data-mi="${msgs.length - 1}"]`)
      : null;
    requestAnimationFrame(() => {
      if (target) {
        const top = log.scrollTop + target.getBoundingClientRect().top - log.getBoundingClientRect().top - 8;
        log.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
      } else if (grew || busy || (upload && !upload.result)) {
        log.scrollTo({ top: log.scrollHeight, behavior: "smooth" });
      }
    });
  }, [msgs, busy, upload, landing]);
  const convLoaded = useRef(false);
  const loadChats = () => api<{ items?: ChatItem[] }>("/api/chats", token).then((d) => setChats(d?.items ?? [])).catch(() => {});
  useEffect(() => {
    convLoaded.current = false;
    loadChats().finally(() => { convLoaded.current = true; });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);
  useEffect(() => {
    if (!convLoaded.current || busy || !msgs.length) return;
    const t = setTimeout(() => {
      const keep = msgs.filter((m) => !m.error).map((m) => ({ ...m, retry: undefined, reply: m.reply ? { ...m.reply, pending: null } : undefined }));
      api(`/api/chats/${chatId}`, token, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ messages: keep }) }).then(loadChats).catch(() => {});
    }, 600);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [msgs, busy, token, chatId]);
  function openChat(id: string) {
    api<{ messages?: Msg[] }>(`/api/chats/${id}`, token).then((d) => {
      const restored = (d?.messages ?? []).filter((m) => m && (m.role === "user" || m.role === "assistant"));
      setChatId(id); setMsgs(restored); setPa(null); setUpload(null); setDocId(null); setHintAt(null); setSkipped(new Set());
      const lastVisual = restored.reduce((acc, m, i) => (m.reply && (m.reply.spec || m.reply.legacy) ? i : acc), -1);
      setSideMsg(lastVisual >= 0 && window.matchMedia("(min-width: 1100px)").matches ? lastVisual : null);
      setDrawer(false); setPanel("");
    }).catch(() => {});
  }
  function removeChat(id: string) {
    setDelChat("");
    api(`/api/chats/${id}`, token, { method: "DELETE" }).then(loadChats).catch(() => {});
    if (id === chatId) newConversation();
  }
  function newConversation() {
    setMsgs([]); setSideMsg(null); setPa(null); setUpload(null); setDocId(null); setHintAt(null); setSkipped(new Set());
    setChatId(newChatId()); setPanel("");
    setSettings(false); setDrawer(false);
    setTimeout(() => inputRef.current?.focus(), 80);
  }
  useEffect(() => {
    if (!attach) return;
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") setAttach(false); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [attach]);
  useEffect(() => {
    if (!drawer) return;
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") setDrawer(false); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [drawer]);

  function sendFile(file: File) {
    const preview = file.type.startsWith("image/") ? URL.createObjectURL(file) : undefined;
    setUpload({ name: file.name, preview, progress: 0 }); setUploadAt(msgs.length);
    setAttach(false);
    const fd = new FormData();
    fd.append("file", file);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/documents");
    xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    if (visitorId()) xhr.setRequestHeader("X-Visitor-Id", visitorId());
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) setUpload((u) => u && { ...u, progress: Math.round((e.loaded / e.total) * 95) });
    };
    xhr.upload.onload = () => setUpload((u) => u && { ...u, progress: 100 });
    xhr.onload = () => {
      let d: any = {};
      try { d = JSON.parse(xhr.responseText); } catch { /* keep empty */ }
      if (xhr.status >= 400) {
        setUpload((u) => u && { ...u, progress: 100, error: d.detail ?? `HTTP ${xhr.status}` });
        return;
      }
      const result = normalizeDoc(d);
      setUpload((u) => u && { ...u, progress: 100, result });
      if (result.id) setDocId(result.id);
      loadDocs();
    };
    xhr.onerror = () => setUpload((u) => u && { ...u, progress: 100, error: "Network error" });
    xhr.send(fd);
  }

  async function useSample(sample: Sample, variant: Variant) {
    setUpload({ name: sample.title, progress: 100 }); setUploadAt(msgs.length);
    try {
      const r = await fetch(`/api/samples/${sample.id}/use?variant=${variant}`, { method: "POST", headers: apiHeaders(token) });
      const d: any = await r.json().catch(() => ({}));
      if (!r.ok) { setUpload((u) => u && { ...u, error: d.detail ?? `HTTP ${r.status}` }); return; }
      const result = normalizeDoc(d);
      setUpload((u) => u && { ...u, result });
      if (result.id) setDocId(result.id);
      loadDocs();
      setTimeout(loadDocs, 1500);
    } catch {
      setUpload((u) => u && { ...u, error: "Network error" });
    }
  }

  function askAbout(id: string | undefined, name: string, question?: string) {
    if (id) setDocId(id);
    if (question) {
      setUpload(null);
      setDrawer(false);
      ask(question, id ? { document_id: id } : {});
      return;
    }
    const known = persona.documents?.includes(name);
    setInput(question ?? (known || /lohn|payslip|reminder|mahnung/i.test(name) || !persona.document_question
      ? persona.document_question
      : `What are the key points of ${name}?`));
    setDrawer(false);
  }

  async function ask(text: string, opts: AskOpts = {}) {
    const q = text.trim();
    if (!q || busy) return;
    let attach = opts.document_id ?? docId ?? undefined;
    if (!opts.document_id && demoDoc.current && attach === demoDoc.current && LEAVES_LETTER.test(q)) {
      attach = undefined; demoDoc.current = null; setDocId(null);
    }
    if (!opts.intent && !opts.recipe_id && INSIGHT_ASK.test(q) && !OPT_IN.test(q)) {
      setMsgs((m) => [...m, { role: "user", content: q }, { role: "assistant", content: "Here is what I can see in your accounts right now.", insights: true, local: true }]);
      setInput(""); setDrawer(false); prof.markSeen("intro"); prof.markSeen("onboarded");
      return;
    }
    const history = msgs.filter((m) => !m.error && !m.local && !m.insights).map((m) => ({ role: m.role, content: m.content }));
    const t0 = performance.now();
    setMsgs((m) => [...m, { role: "user", content: q, question: q }]);
    setDemoKick((k) => k + 1);
    setInput(""); setBusy(true); setDrawer(false); setAttach(false); prof.markSeen("intro"); prof.markSeen("onboarded");
    if (prof.profile && !prof.profile.color) prof.setColor("petrol").catch(() => {});
    try {
      const raw = await api<any>("/api/agent", token, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          messages: [...history, { role: "user", content: q }], document_id: attach,
          context: opts.context ? { ...(getEbankingContext() ?? {}), ...opts.context } : getEbankingContext() ?? undefined, intent: opts.intent, recipe_id: opts.recipe_id,
        }),
      });
      const reply = normalizeReply(raw);
      reply.ms = Math.round(performance.now() - t0);
      if (!seenHint.current && reply.configured && hasFootnote(reply)) {
        seenHint.current = true;
        setHintAt(msgs.length + 1);
        prof.markSeen("trust_hint");
      }
      setMsgs((m) => [...m, { role: "assistant", content: reply.text, reply, question: q }]);
      const chartAnswer = hasChart(reply.spec) || !!reply.legacy;
      flash(chartAnswer ? "chart" : "speaking", chartAnswer ? 2200 : 1800);
      if (wide && (reply.spec || reply.legacy || reply.pending)) setSideMsg(msgs.length + 1);
      if (reply.pending) { setPa(reply.pending); setStates((s) => ({ ...s, [reply.pending!.id]: "pending" })); }
    } catch (e) {
      setMsgs((m) => [...m, { role: "assistant", error: true, content: friendlyError(e), retry: isBusy(e) ? { text: q, opts } : undefined }]);
    } finally { setBusy(false); }
  }
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (stageOn && input.trim()) { unlock(); setFresh(true); }
    if (refineRid && input.trim()) { const rid = refineRid; setRefineRid(null); ask(input, { intent: "refine_chart", recipe_id: rid }); return; }
    ask(input);
  };
  const prefill = (t: string) => { setInput(t); setDrawer(false); setTimeout(() => inputRef.current?.focus(), 50); };

  const figEvidence = (f: Figure): Evidence => ({ title: f.label, valueText: figText(f), ids: f.source_booking_ids ?? [], document: f.source_document, quote: f.source_quote, api: f.source_api && f.source_api !== "bookings" ? f.source_api : null, parts: f.parts });

  function withQuestions(text: string, key: number) {
    const bits = text.split(/([^.!?\n]*[A-Za-z][^.!?\n]*\?)/g);
    return bits.map((b, j) => (j % 2 ? <Fragment key={`${key}-${j}`}>{/^\s/.test(b) ? " " : ""}<strong className="ask-q">{b.trim()}</strong></Fragment> : <Fragment key={`${key}-${j}`}>{b}</Fragment>));
  }
  function renderText(m: Msg) {
    const lines = m.content.split("\n");
    const bullet = (l: string | undefined) => /^\s*[-•*]\s+/.exec(l ?? "");
    const out: ReactNode[] = [];
    let items: ReactNode[] = [];
    lines.forEach((ln, li) => {
      const b = bullet(ln);
      if (b) items.push(<li key={li}>{renderLine(m, ln.slice(b[0].length))}</li>);
      else {
        if (items.length) { out.push(<ul key={`ul${li}`} className="txt-list">{items}</ul>); items = []; }
        const nl = li < lines.length - 1 && !bullet(lines[li + 1]) ? "\n" : "";
        out.push(<Fragment key={li}>{renderLine(m, ln)}{nl}</Fragment>);
      }
    });
    if (items.length) out.push(<ul key="ul-end" className="txt-list">{items}</ul>);
    return out;
  }
  function renderLine(m: Msg, line: string) {
    const figs = new Map((m.reply?.figures ?? []).map((f) => [f.id, f]));
    const parts = line.split(/(\[F\d+\])/g);
    const path = m.reply?.basedOn?.movements_path;
    return parts.map((part, i) => {
      const f = figs.get(part.slice(1, -1));
      const next = parts[i + 1] ? figs.get(parts[i + 1].slice(1, -1)) : undefined;
      if (!f) {
        if (!next) return <Fragment key={i}>{withQuestions(part, i)}</Fragment>;
        const t = figText(next);
        const cut = part.replace(/\(?\s*$/, "");
        return <Fragment key={i}>{cut.trimEnd().endsWith(t) ? cut.trimEnd().slice(0, -t.length) : part}</Fragment>;
      }
      const ev = figEvidence(f);
      if (!ev.ids.length && !ev.document && !ev.api) {
        return path && inFrame()
          ? <button key={i} className="chip" onClick={() => navigateEbanking(path)}>{figText(f)}</button>
          : <b key={i}>{figText(f)}</b>;
      }
      return (
        <button key={i} className="chip" onClick={() => setEv(ev)}>
          {figText(f)}<sup>{f.id.replace("F", "")}</sup>
        </button>
      );
    });
  }

  const pendCard = (pend: PendingAction) => (
    <div className={`pend ${states[pend.id] ?? "pending"}`}>
      <span className="grow">
        <strong>{pend.title}</strong>
        <span className="muted small"> - {(states[pend.id] ?? "pending") === "pending" ? "waiting for your confirmation" : states[pend.id]}</span>
      </span>
      {(states[pend.id] ?? "pending") === "pending" && <button className="mini" onClick={() => setPa(pend)}>Review</button>}
    </div>
  );
  const removeWatch = (id: string) => {
    api(`/api/actions/${encodeURIComponent(id)}/cancel`, token, { method: "POST" }).then(loadLog).catch(() => loadLog());
  };
  const pinned = (w: WidgetSpec) => pins.some((p) => p.title === w.title);
  const togglePin = (w: WidgetSpec) =>
    savePins(pinned(w) ? pins.filter((p) => p.title !== w.title) : [...pins, { title: w.title, widget: w }]);

  function highlight(id: string) {
    if (glowTimer.current) clearTimeout(glowTimer.current);
    setGlow("");
    setTimeout(() => {
      setGlow(id);
      document.querySelector(`.room [data-wid="${CSS.escape(id)}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
    }, 120);
    glowTimer.current = setTimeout(() => setGlow(""), 2200);
  }
  function showNewWidget() {
    setToast(null);
    setSettings(false); setPanel(""); setSec("dash"); setDrawer(true);
    if (newWidget.current) highlight(newWidget.current);
  }
  function resolved(id: string, s: ActionState, kind?: string) {
    setStates((x) => ({ ...x, [id]: s }));
    if (s === "confirmed") { flash("done", 2400); prof.reload(); }
    loadLog();
    const before = new Set((dashes ?? []).flatMap((d) => d.built.map((w) => w.id)));
    loadDashes().then((list) => {
      if (s !== "confirmed" || kind !== "pin_widget") return;
      const built = list.flatMap((d) => d.built);
      const added = built.find((w) => !before.has(w.id)) ?? built[built.length - 1];
      newWidget.current = added?.id ?? "";
      setToast({ text: "Added to your dashboard" });
      if (toastTimer.current) clearTimeout(toastTimer.current);
      toastTimer.current = setTimeout(() => setToast(null), 9000);
      if (drawer && sec === "dash" && !settings && !panel && added) highlight(added.id);
    });
  }

  function openView(view: "" | "watches" | "goals") {
    const current = settings ? "settings" : panel;
    if (drawer && current === view) { setDrawer(false); return; }
    setSettings(false); setPanel(view); setDrawer(true);
  }
  const docTitle = (id: string) => docs.find((d) => String(d.id) === id)?.filename;
  useEffect(() => {
    const open = (e: Event) => {
      const id = (e as CustomEvent<string>).detail;
      if (!id) return;
      setDocId(id); setSettings(false); setPanel(""); setSec("docs"); setDrawer(true); loadDocs();
    };
    window.addEventListener("trustroom:open-doc", open);
    return () => window.removeEventListener("trustroom:open-doc", open);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const watches = (log ?? []).filter((a) => a.kind === "create_watch");
  const [goalLine, setGoalLine] = useState("");
  useEffect(() => {
    let live = true;
    api<any>("/api/goals", token).then((d) => {
      const figs = new Map<string, Figure>((d?.figures ?? []).map((f: Figure) => [f.id, f]));
      const g = (d?.items ?? []).find((i: any) => figs.get(i.target_fig));
      if (!live) return;
      if (!g) { setGoalLine(""); return; }
      const n = (v: number) => Math.round(v).toLocaleString("de-CH");
      setGoalLine(`Your goal ${g.name}: CHF ${n(g.saved_fig ? figs.get(g.saved_fig)?.value ?? 0 : 0)} of ${n(figs.get(g.target_fig)!.value)}`);
    }).catch(() => { if (live) setGoalLine(""); });
    return () => { live = false; };
  }, [token, log]);
  const firstAlert = watches.find((w) => w.status === "confirmed");
  const ownLine: { text: string; view: "goals" | "watches" } | null = goalLine
    ? { text: goalLine, view: "goals" }
    : firstAlert ? { text: `Your alert: ${firstAlert.title}`, view: "watches" } : null;
  const alertsShown = !!dashes?.some((d) => d.hasAlerts);
  const showAlerts = () => ask("Show my alerts on my dashboard.", { intent: "pin_alerts_widget" });
  const visualsPref = Array.isArray(prof.profile?.answers.tone) && (prof.profile?.answers.tone as string[]).includes("visuals");
  useEffect(() => { if (sideMsg !== null && !msgs[sideMsg]) setSideMsg(null); }, [msgs, sideMsg]);
  const [sideFlash, setSideFlash] = useState(false);
  const sideReply = sideMsg !== null ? msgs[sideMsg]?.reply : undefined;
  useEffect(() => {
    if (sideMsg === null) return;
    setSideFlash(true);
    const t = setTimeout(() => setSideFlash(false), 1000);
    return () => clearTimeout(t);
  }, [sideMsg, sideReply]);
  useEffect(() => { if (!wide) setSideMsg(null); }, [wide]);
  if (prof.profile && returning.current === null) returning.current = prof.profile.seen.includes("onboarded");
  const stageOn = !!prof.profile && msgs.length === 0 && !prof.profile.seen.includes("onboarded") && !prof.profile.seen.includes("intro");
  function setPrefs(p: { style: "short" | "rich"; focus?: string }) {
    const cur = prof.profile?.answers.tone;
    const keep = (Array.isArray(cur) ? cur : []).filter((t) => t === "en" || t === "de");
    prof.save({ ...(prof.profile?.answers ?? {}), tone: [...keep, ...(p.style === "short" ? ["short"] : ["detailed", "visuals"])], ...(p.focus ? { focus: [p.focus] } : {}) })
      .then(() => { loadLog(); setInsVersion((v) => v + 1); }).catch(() => {});
  }
  function unlock() {
    unlockedOnce.current = true;
    setUnlocking(true);
    setTimeout(() => setUnlocking(false), 1000);
  }
  useEffect(() => { if (!stageOn) setStageAsk(false); }, [stageOn]);
  useEffect(() => {
    if (prof.profile && !stageOn && !unlockedOnce.current && msgs.length === 0) unlock();
  }, [prof.profile, stageOn, msgs.length]);
  useLayoutEffect(() => {
    const f = flyFrom.current;
    if (!f || msgs.length === 0) return;
    flyFrom.current = null;
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    const bots = document.querySelectorAll<HTMLElement>(".log .agutter .trustbot");
    const el = bots[bots.length - 1];
    if (!el) return;
    const r = el.getBoundingClientRect();
    el.style.position = "relative"; el.style.zIndex = "5";
    el.animate(
      [{ transform: `translate(${f.x - (r.left + r.width / 2)}px, ${f.y - (r.top + r.height / 2)}px) scale(${f.w / r.width})` }, { transform: "none" }],
      { duration: 700, easing: "cubic-bezier(0.25, 0.8, 0.3, 1)" },
    ).finished.catch(() => {}).finally(() => { el.style.position = ""; el.style.zIndex = ""; });
  }, [msgs.length, busy]);
  function finishStage(id: string | null) {
    const el = document.querySelector<HTMLElement>(".stage .trustbot");
    if (el && id) {
      const r = el.getBoundingClientRect();
      flyFrom.current = { x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width };
      setLanding(true);
      setTimeout(() => setLanding(false), 1400);
    }
    unlock(); setFresh(true);
    prof.markSeen("onboarded"); prof.markSeen("intro");
    if (prof.profile && !prof.profile.color) prof.setColor("petrol").catch(() => {});
    if (id) starter(id);
    else setTimeout(() => inputRef.current?.focus(), 350);
  }
  const docCard = upload ? <DocCard u={upload} onAsk={askAbout} evidence={setEv} busy={busy} /> : null;
  const lastA = busy ? -2 : msgs.reduce((acc, m, i) => (m.role === "assistant" ? i : acc), -1);
  const botState: BotState = unlocking ? "unlock" : busy ? "thinking" : phase ?? "calm";

  function starter(id: string) {
    prof.markSeen("intro");
    if (id === "month") { ask("Will my money last this month, until payday?"); return; }
    if (id === "where") { ask("Where does my money go?"); return; }
    const say = (text: string, picks?: ("upload" | "photo")[]) => setMsgs((m) => [...m, { role: "assistant", content: text, local: true, picks }]);
    if (id === "doc") {
      say("Add the letter with the paperclip, or take a photo. Then ask me about it, and I will show where each answer comes from.", ["upload", "photo"]);
    } else if (id === "goal") {
      setMsgs((m) => [...m, { role: "user", content: "Help me save for something", local: true }]);
      say("What are you saving for, and how much? For example: “I want to save CHF 1’000 for a trip by summer.”");
      setTimeout(() => inputRef.current?.focus(), 50);
    }
  }

  return (
    <div className={`app mode-${mode}`} style={assistantVars(prof.profile?.color)}>
      {!embedded && (
        <header className="top">
          <h1>TrustRoom</h1>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={`/personas/avatar-${session.username}.svg`} alt="" className="avatar sm" onError={(e) => { e.currentTarget.style.display = "none"; }} />
          <span className="muted small hide-m">{session.customer.first_name} {session.customer.last_name}</span>
        </header>
      )}

      <div className={`cols${drawer ? " drawer-open" : ""}${wide && !stageOn ? " has-visual" : ""}`}>
        {drawer && <div className="drawer-scrim" onClick={() => setDrawer(false)} aria-hidden="true" />}
        <section className={`panel room ${drawer ? "show" : ""}`} aria-label="My room" aria-hidden={!drawer}>
          {!settings && panel === "watches" && (
            <WatchesPanel watches={watches} onRemove={removeWatch} onBack={() => setPanel("")} onClose={() => setDrawer(false)}
              onNew={() => { setDrawer(false); prefill("Tell me when "); }} />
          )}
          {!settings && panel === "chats" && (
            <>
              <div className="row">
                <button className="ghost ic" aria-label="Back to My room" title="Back" onClick={() => setPanel("")}><Icon name="back" size={20} /></button>
                <h2 className="grow">Chats</h2>
                <button className="ghost ic" aria-label="Close" title="Close" onClick={() => setDrawer(false)}><Icon name="cross" size={20} /></button>
              </div>
              <button className="wide" onClick={newConversation}><Icon name="plus" /> New chat</button>
              {chats.length === 0 ? (
                <p className="panel-hint">No earlier chats yet. Your chats are kept here, inside your bank.</p>
              ) : (
                <ul className="docs">
                  {chats.map((c) => (
                    <li key={c.id} className={c.id === chatId ? "on" : undefined}>
                      <button type="button" className="linklike grow chat-open" onClick={() => openChat(c.id)} aria-current={c.id === chatId ? "true" : undefined}>
                        <span className="brk" title={c.title}>{c.title}</span>
                        <span className="muted small"> {new Date(c.updated * 1000).toLocaleString("de-CH", { dateStyle: "short", timeStyle: "short" })}</span>
                      </button>
                      {delChat === c.id ? (
                        <span className="abtns">
                          <button className="mini" onClick={() => removeChat(c.id)}>Delete</button>
                          <button className="mini ghost" onClick={() => setDelChat("")}>Keep</button>
                        </span>
                      ) : (
                        <button className="mini ghost" aria-label={`Delete chat: ${c.title}`} onClick={() => setDelChat(c.id)}>Delete</button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
          {!settings && panel === "goals" && (
            <GoalsPanel token={token} version={log} onEvidence={setEv} onBack={() => setPanel("")} onClose={() => setDrawer(false)}
              onPrefill={(t) => { setDrawer(false); prefill(t); }} />
          )}
          {!settings && !panel && (
            <>
          <div className="roomhead">
            <div role="tablist" className="seg grow" aria-label="My room">
              {([["docs", "Documents"], ["dash", "Dashboards"]] as const).map(([k, l]) => (
                <button key={k} role="tab" aria-selected={sec === k} title={l} className={sec === k ? "on" : ""} onClick={() => setSec(k)}>{l}</button>
              ))}
            </div>
            <button className="ghost ic" aria-label="Close My room" title="Close" onClick={() => setDrawer(false)}><Icon name="cross" size={20} /></button>
          </div>

          {sec === "docs" && (
            <>
              {docs.length === 0 && <p className="muted small">No documents yet. Use the paperclip button next to the message field to add a file or take a photo.</p>}
              <ul className="docs">
                {docs.map((d) => (
                  <li key={d.id} className={docId === String(d.id) ? "sel" : ""}>
                    <div className="grow">
                      <span className="brk" title={d.filename}>{d.filename}</span>
                      {cleanText(d.description) && <div className="muted small brk">{cleanText(d.description)}</div>}
                    </div>
                    <button className="ghost" onClick={() => askAbout(String(d.id), d.filename)}>Ask</button>
                  </li>
                ))}
              </ul>
              <Samples token={token} refreshKey={docs.length} busy={!!upload && !upload.result && !upload.error} onUse={useSample} />
            </>
          )}

          {sec === "dash" && (
            <>
              {dashes === null && <p className="muted small">Loading...</p>}
              {dashes?.length === 0 && <p className="muted small">No dashboards found.</p>}
              <div className="dgrid">
                {dashes?.map((d, i) => (
                  <div className="card" key={d.id}>
                    <strong className="brk">{d.name}</strong>
                    <span className="muted small">{d.isDefault ? "Default - " : ""}{d.widgets} {d.widgets === 1 ? "widget" : "widgets"}</span>
                    {d.built.map((w) => (
                      <div className={`wrow${glow === w.id ? " glow" : ""}`} key={w.id} data-wid={w.id}>
                        <span className="brk small grow">{w.title}</span>
                        <BuiltButton onClick={() => setBuilt({ recipeId: w.recipeId, title: w.title })} />
                      </div>
                    ))}
                    <div className="row wrap">
                      {inFrame() && <button className="ghost mini" onClick={() => navigateEbanking(`/dashboard/${d.id}`)}>Open</button>}
                      <button className="ghost mini ic" aria-label={`Move ${d.name} up`} disabled={i === 0 || busy}
                        onClick={() => ask(`Move my dashboard "${d.name}" one position up.`, { intent: "update_dashboard" })}><Icon name="up" size={16} /></button>
                      <button className="ghost mini ic" aria-label={`Move ${d.name} down`} disabled={i === (dashes?.length ?? 0) - 1 || busy}
                        onClick={() => ask(`Move my dashboard "${d.name}" one position down.`, { intent: "update_dashboard" })}><Icon name="down" size={16} /></button>
                    </div>
                  </div>
                ))}
              </div>
              <button className="ghost wide" onClick={() => prefill("Create a new dashboard called ")}><Icon name="plus" /> New dashboard</button>
              <p className="muted small">Changes to dashboards always ask for your confirmation first.</p>
              {pins.length > 0 && <h3>Saved here</h3>}
              {pins.map((p) => (
                <div className="card" key={p.title}>
                  <div className="row">
                    <strong className="grow brk">{p.title}</strong>
                    <button className="ghost" onClick={() => savePins(pins.filter((x) => x.title !== p.title))}>Remove</button>
                  </div>
                  <LegacyChart spec={p.widget} />
                </div>
              ))}
            </>
          )}

            </>
          )}
          {settings && (
            <>
              <div className="row">
                <button className="ghost ic" aria-label="Back to My room" title="Back" onClick={() => setSettings(false)}><Icon name="back" size={20} /></button>
                <h2 className="grow">Settings</h2>
                <button className="ghost ic" aria-label="Close My room" title="Close" onClick={() => setDrawer(false)}><Icon name="cross" size={20} /></button>
              </div>
              <h3>Assistant</h3>
              <p className="muted small">The colour tints Trustli and a few small accents.</p>
              <div className="swatchrow" role="group" aria-label="Assistant colour">
                {ASSISTANT_COLORS.map((c) => (
                  <button key={c.id} className="swatch" style={{ ["--sw" as string]: c.hex }} aria-label={c.label} title={c.label} aria-pressed={colorOf(prof.profile?.color).id === c.id} onClick={() => prof.setColor(c.id).catch(() => {})} />
                ))}
              </div>
              <h3>Conversation</h3>
              <p className="muted small">Each visit starts a new chat. Earlier chats are kept under Chats, where you can continue or delete them.</p>
              <button className="ghost wide" onClick={newConversation} disabled={busy || msgs.length === 0}>New chat</button>
              {prof.profile?.overview && (
                <div className="row wrap">
                  <span className="muted small grow">A short overview is shown when you open the room.</span>
                  <button className="ghost mini" onClick={() => prof.overviewOff().catch(() => {})}>Turn off</button>
                </div>
              )}
              <h3>Saving tips from your bank</h3>
              <div className="row wrap">
                <span className="muted small grow">{prof.profile?.tips ? "On: matching bank offers may appear under your saving answers." : prof.profile?.tipsDeclined ? "Off: you said no thanks, so the chat does not ask again." : "Off: the chat asks first when an offer fits your saving question."}</span>
                <button className="ghost mini" aria-pressed={!!prof.profile?.tips} onClick={() => prof.setTips(!prof.profile?.tips).catch(() => {})}>{prof.profile?.tips ? "Turn off" : "Turn on"}</button>
                {!prof.profile?.tips && prof.profile?.tipsDeclined && <button className="linklike small" onClick={() => prof.setTips(false, false).catch(() => {})}>Ask me again</button>}
              </div>
              <h3>Alerts</h3>
              <p className="muted small">Notifications you set up &ndash; for example when your balance gets low or a payment arrives. Remove them anytime.</p>
              <button className="wide" onClick={() => prefill("Tell me when ")}><Icon name="plus" /> New alert</button>
              {watches.some((w) => w.status === "confirmed") && dashes !== null && !alertsShown && (
                <button className="wide ghost" onClick={showAlerts} disabled={busy}>Show on dashboard</button>
              )}
              {alertsShown && <p className="muted small">Your alerts are shown on the dashboard (TrustRoom · Alerts).</p>}
              {log !== null && !watches.some((w) => w.status === "confirmed") && <p className="muted small">No alerts yet.</p>}
              <ul className="docs">
                {watches.filter((w) => w.status === "confirmed").map((w) => (
                  <li key={w.id}>
                    <div className="grow"><span className="brk" title={w.title}>{w.title}</span><div className="muted small">{w.at ? new Date(w.at).toLocaleString("de-CH") : ""}</div></div>
                    <span className={`badge ${w.status === "confirmed" ? "ok" : w.status === "pending" ? "warn" : ""}`}>{w.status === "confirmed" ? "active" : w.status}</span>
                  </li>
                ))}
              </ul>
              <ProfileSection profile={prof.profile} onEdit={() => setOnb("edit")}
                onReset={async () => { await prof.reset(); loadLog(); setInsVersion((v) => v + 1); }} />
              <MemorySection token={token} version={log} onReview={setPa} onChanged={loadLog} />
              <h3>Action log</h3>
              <p className="muted small">Everything the assistant proposed and what you decided.</p>
              {log === null && <p className="muted small">Loading...</p>}
              {log?.length === 0 && <p className="muted small">No actions yet.</p>}
              <ul className="docs">
                {log?.map((a) => (
                  <li key={a.id}>
                    <div className="grow"><span className="brk" title={a.title}>{a.title}</span><div className="muted small">{kindLabel(a.kind)}{a.at ? ` - ${new Date(a.at).toLocaleString("de-CH")}` : ""}</div></div>
                    <span className={`badge ${a.status === "confirmed" ? "ok" : a.status === "pending" ? "warn" : ""}`}>{a.status}</span>
                  </li>
                ))}
              </ul>
              {!embedded && (
                <>
                  <h3>Customer</h3>
                  <p className="muted small">Signed in as {session.customer.first_name} {session.customer.last_name}.</p>
                  <button className="ghost wide" onClick={onLogout}>Switch customer</button>
                </>
              )}
              {demo && (
                <>
                  <h3>Demo</h3>
                  <p className="muted small">Start demo clears your own TrustRoom data (the shared bank stays untouched) and shows the bill reminder after the delay.</p>
                  <div className="row wrap">
                    <label className="small muted" htmlFor="demo-delay">Reminder after</label>
                    <input id="demo-delay" className="demo-delay" type="number" min={5} max={900} step={5} value={demoDelay}
                      onChange={(e) => setDemoDelay(Math.max(5, Math.min(900, Number(e.target.value) || 90)))} />
                    <span className="small muted grow">s</span>
                    <button className="ghost mini" disabled={demoStarting} onClick={startDemoHere}>{demoStarting ? "Starting..." : "Start demo"}</button>
                  </div>
                  {resetStep === "idle" && <button className="ghost wide" onClick={() => setResetStep("confirm")}>Reset demo</button>}
                  {resetStep !== "idle" && (
                    <>
                      <p className="muted small">This clears all demo data for every persona.</p>
                      <div className="abtns">
                        <button disabled={resetStep === "busy"} onClick={resetDemo}>{resetStep === "busy" ? "Resetting..." : "Confirm"}</button>
                        <button className="ghost" disabled={resetStep === "busy"} onClick={() => setResetStep("idle")}>Cancel</button>
                      </div>
                    </>
                  )}
                  {resetErr && <p className="muted small">Reset failed: {resetErr}</p>}
                </>
              )}
            </>
          )}
        </section>

        <section className={`panel chat show${stageOn ? " stage-on" : ""}${stageOn && stageAsk ? " stage-ask" : ""}`}>
          {stageOn && <Stage onColor={(id) => prof.setColor(id).catch(() => {})} onPrefs={setPrefs} onFinish={finishStage}
            onAskStep={() => { setStageAsk(true); setTimeout(() => inputRef.current?.focus(), 350); }} />}
          {demo && <DemoReminder token={token} asks={demoKick} hold={stageOn} onEvidence={setEv} onPrepare={prepareDemoPayment} onLetter={showDemoLetter} />}
          <div ref={logRef} className={`log${landing ? " landing" : ""}`}>
            {facts.length >= 2 && !(wide && sideMsg === null) && (
              <section className="knows" aria-label="What I know about you">
                <div className="knows-head">
                  <strong>What I know about you</strong>
                  <button className="linklike small" onClick={() => { setSettings(true); setDrawer(true); }}>Edit</button>
                  <button className="linklike small" aria-expanded={knowsOpen} onClick={toggleKnows}>{knowsOpen ? "Hide" : "Show"}</button>
                </div>
                {knowsOpen && <p className="knows-text brk">{facts.slice(0, 3).map((f) => f.replace(/^[A-Za-z ]+: /, "")).join(" · ")}</p>}
              </section>
            )}
            {prof.profile?.color && msgs.length === 0 && !stageOn && (
              <div className="hero">
                {!wide && <TrustBot state={botState} size={160} title="Trustli" />}
                <p className="hero-ask">{fresh || !returning.current ? `Hi ${session.customer.first_name}. ${START_ASK}` : `Welcome back, ${session.customer.first_name}. ${START_ASK}`}</p>
                <div className="starters" role="group" aria-label="Ways to start">
                  {STARTERS.map((s) => <button key={s.id} className="sc" onClick={() => starter(s.id)} disabled={busy}>{s.label}</button>)}
                </div>
                {ownLine && <button type="button" className="linklike small hero-own" onClick={() => openView(ownLine.view)}>{ownLine.text}</button>}
                {chats[0] && chats[0].id !== chatId && (
                  <button type="button" className="linklike small hero-own" onClick={() => openChat(chats[0].id)}>Continue your last chat: &ldquo;{chats[0].title}&rdquo;</button>
                )}
              </div>
            )}
            {prof.profile?.color && prof.profile.overview && msgs.length === 0 && (
              <InsightsBlock token={token} version={insVersion} onEvidence={setEv} onReview={setPa} kinds={OVERVIEW_KINDS} />
            )}
            {msgs.map((m, i) => (
              <Fragment key={i}>
              {upload && uploadAt === i && docCard}
              <div data-mi={i} className={m.role === "assistant" ? "arow" : "urow"}>
                {m.role === "assistant" && <div className="agutter">{lastA === i && !busy && <TrustBot state={botState} size={40} static title="Trustli" />}</div>}
                <div className={`msg ${m.role} ${m.error ? "error" : ""}`}>
                  {m.role === "assistant" && m.reply && !m.reply.configured ? (
                    <div className="notice">
                      <strong>Apertus not configured</strong>
                      <p>{m.content}</p>
                      <p className="small">Accounts, bookings and document reading still work; analysis starts once the model key is set.</p>
                    </div>
                  ) : (
                    <div className="txt">{m.role === "assistant" && !m.error ? renderText(m) : m.content}</div>
                  )}
                  {m.picks && (
                    <div className="fup" role="group" aria-label="Add the letter">
                      <div className="row">
                        {m.picks.includes("upload") && <button type="button" className="ghost mini" onClick={() => fileRef.current?.click()}><Icon name="clip" size={16} /> Upload the letter</button>}
                        {m.picks.includes("photo") && <button type="button" className="ghost mini" onClick={() => photoRef.current?.click()}><Icon name="camera" size={16} /> Take a photo</button>}
                      </div>
                    </div>
                  )}
                  {m.insights && (
                    <InsightsBlock token={token} version={insVersion} onEvidence={setEv} onReview={setPa} kinds={ASKED_KINDS}
                      emptyText="Nothing unusual or changed that I can see right now."
                      onLoaded={(items) => { if (items.some((x) => x.kind === "unusual")) flash("hint", 4000); }} />
                  )}
                  {m.retry && !busy && i === msgs.length - 1 && (
                    <button className="ghost mini" onClick={() => { const r = m.retry!; setMsgs((x) => x.slice(0, -2)); ask(r.text, r.opts); }}>Try again</button>
                  )}
                  {m.reply && (m.reply.spec || m.reply.legacy) && (
                    <Answer wide={wide} sideEl={sideEl} sideActive={sideMsg === i}
                      reply={m.reply} token={token} setEv={setEv} docTitle={docTitle} askDoc={(id) => askAbout(id, docTitle(id) ?? "")}
                      showCharts={WANTS_CHART.test(m.question ?? "") || visualsPref || (m.reply?.recipeId ?? "").startsWith("R-refined_chart")}
                      choose={(pattern, category, label) => ask(`Always file "${pattern}" under ${label}.`, { intent: "save_rule", context: { pattern, category } })}
                      onPin={() => ask("Add this to my dashboard.", { intent: "pin_widget", recipe_id: m.reply!.recipeId ?? undefined, ...(pickedView.kind ? { context: { chart_view: pickedView.kind } } : {}) })}
                      onRefine={() => { setRefineRid(m.reply!.recipeId ?? null); prefill("Refine the chart: "); }}
                      legacyPinned={m.reply.legacy ? pinned(m.reply.legacy) : false}
                      onLegacyPin={() => m.reply!.legacy && togglePin(m.reply!.legacy)}
                      onAsk={ask} onReview={(p) => { setPa(p); setStates((x) => ({ ...x, [p.id]: "pending" })); }}
                      extra={m.reply.product && hasGoal(m.reply.spec) ? (
                        <ProductCards items={[m.reply.product]} token={token} recipeId={m.reply.recipeId}
                          onEvidence={setEv} onReview={(p) => { setPa(p); setStates((x) => ({ ...x, [p.id]: "pending" })); }} />
                      ) : null} />
                  )}
                  {m.reply && (m.reply.product || m.reply.products.length > 0) && !hasGoal(m.reply.spec) && (
                    <ProductCards items={m.reply.products.length ? m.reply.products : [m.reply.product!]} token={token} recipeId={m.reply.recipeId}
                      onEvidence={setEv} onReview={(p) => { setPa(p); setStates((x) => ({ ...x, [p.id]: "pending" })); }} />
                  )}
                  {m.reply?.pending && !(wide && sideMsg === i && sideEl) && pendCard(m.reply.pending)}
                  {m.reply?.pending && wide && sideMsg === i && sideEl && createPortal(pendCard(m.reply.pending), sideEl)}
                  {wide && (m.reply?.spec || m.reply?.legacy || m.reply?.pending) && (
                    sideMsg === i
                      ? null
                      : <button type="button" className="ghost mini ref" onClick={() => setSideMsg(i)}>Show on the right <span aria-hidden="true">&rarr;</span></button>
                  )}
                  {m.reply?.pending?.kind === "create_watch" && states[m.reply.pending.id] === "confirmed" && dashes !== null && !alertsShown && (
                    <p className="advisor small muted">
                      Also show alerts on your dashboard?{" "}
                      <button className="linklike small" onClick={showAlerts} disabled={busy}>Show on dashboard</button>
                    </p>
                  )}
                  {m.reply?.headsUp && (
                    <div className="headsup" role="status">
                      <Icon name="warn" size={18} />
                      <span className="grow">{m.reply.headsUp.text}</span>
                      {m.reply.headsUp.ask && <button type="button" className="ghost mini" onClick={() => ask(m.reply!.headsUp!.ask)} disabled={busy}>Show the reminder</button>}
                    </div>
                  )}
                  {m.reply?.advisorSuggested && !m.reply.pending && (
                    <p className="advisor small muted">
                      Want to talk it through with a person at your bank?{" "}
                      <button className="linklike small" onClick={() => ask("Please bring in an advisor.", { intent: "advisor_handoff" })} disabled={busy}>Bring in an advisor</button>
                    </p>
                  )}
                  {m.reply && m.reply.configured && <Receipt reply={m.reply} />}
                  {hintAt === i && <p className="tip-hint">Tap a number to see where it comes from.</p>}
                  {m.reply && !m.reply.pending && i === lastA && m.reply.nextAsks.length > 0 && !(m.reply.followUp && !skipped.has(m.reply.followUp.id)) && (
                    <div className="fup" role="group" aria-label="What you could ask next">
                      <div className="row">
                        {m.reply.nextAsks.map((n) => <button key={n.label} className="ghost mini" disabled={busy} onClick={() => ask(n.ask)}>{n.label}</button>)}
                      </div>
                    </div>
                  )}
                  {m.reply?.followUp?.id === "saving_tips_offer" && m.reply.offerCard && !m.reply.pending && (
                    offerAns[i] === "yes" ? (
                      <ProductCards items={[m.reply.offerCard]} token={token} recipeId={m.reply.recipeId}
                        onEvidence={setEv} onReview={(p) => { setPa(p); setStates((x) => ({ ...x, [p.id]: "pending" })); }} />
                    ) : offerAns[i] === "no" ? null : (
                      <div className="fup" role="group" aria-label="Saving options from your bank">
                        <p className="small">{m.reply.followUp.text}</p>
                        <div className="row">
                          {m.reply.followUp.chips.map((c) => (
                            <button key={c.label} className="ghost mini" onClick={() => {
                              const yes = c.offer === "yes";
                              setOfferAns((a) => ({ ...a, [i]: yes ? "yes" : "no" }));
                              prof.setTips(yes, !yes).catch(() => {});
                            }}>{c.label}</button>
                          ))}
                        </div>
                      </div>
                    )
                  )}
                  {m.reply?.followUp && m.reply.followUp.id !== "saving_tips_offer" && !skipped.has(m.reply.followUp.id) && !m.reply.pending && (
                    <FollowUpQuestion fu={m.reply.followUp} extra={i === lastA ? dedupeAsks(m.reply.nextAsks, m.reply.followUp.chips).slice(0, Math.max(0, 3 - m.reply.followUp.chips.length)) : []} onExtra={(t) => { setSkipped((x) => new Set(x).add(m.reply!.followUp!.id)); ask(t); }} onSkip={() => setSkipped((s) => new Set(s).add(m.reply!.followUp!.id))}
                      onRemember={async (text) => {
                        const id = m.reply!.followUp!.id;
                        setSkipped((s) => new Set(s).add(id));
                        try {
                          const pa = await api<PendingAction>("/api/actions", token, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ kind: "save_memory", text }) });
                          setPa(pa);
                        } catch { /* the question stays skipped */ }
                      }}
                      onAsk={(t, intent) => { setSkipped((s) => new Set(s).add(m.reply!.followUp!.id)); ask(t, intent ? { intent } : {}); }}
                      onWatch={async (rule, note) => {
                        setSkipped((s) => new Set(s).add(m.reply!.followUp!.id));
                        try {
                          const pa = await api<PendingAction>("/api/actions", token, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ kind: "create_watch", rule, note }) });
                          setPa(pa); setStates((x) => ({ ...x, [pa.id]: "pending" }));
                        } catch { /* the question stays skipped */ }
                      }}
                      onAct={async (act) => {
                        setSkipped((s) => new Set(s).add(m.reply!.followUp!.id));
                        try {
                          const pa = await api<PendingAction>("/api/actions", token, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(act) });
                          setPa(pa); setStates((x) => ({ ...x, [pa.id]: "pending" }));
                        } catch { /* the question stays skipped */ }
                      }}
                      onPrefill={(t) => { setSkipped((s) => new Set(s).add(m.reply!.followUp!.id)); prefill(t); }} />
                  )}
                </div>
              </div>
              </Fragment>
            ))}
            {busy && (
              <div className="arow">
                <div className="agutter"><TrustBot state={unlocking ? "unlock" : "thinking"} size={44} static title="Trustli is thinking" /></div>
                <div className="msg assistant" role="status"><span className="muted">Thinking<span className="dots-anim" aria-hidden="true"><i>.</i><i>.</i><i>.</i></span></span></div>
              </div>
            )}
            {upload && uploadAt >= msgs.length && docCard}
            <div ref={endRef} />
          </div>
          {docId && (
            <div className="ctx small">
              Document in context
              <button className="ghost" onClick={() => setDocId(null)}>Remove</button>
            </div>
          )}
          <div className="dock">
            <button type="button" className="ghost dock-btn" aria-expanded={drawer && !settings && !panel} onClick={() => openView("")}>
              <Icon name="pdf" size={18} /><span className="dl-long">My room</span><span className="dl-short">Room</span>
            </button>
            <button type="button" className="ghost dock-btn" aria-expanded={drawer && panel === "watches"} onClick={() => openView("watches")}>
              <Icon name="eye" size={18} /><span className="dl-long">Alerts</span><span className="dl-short">Alerts</span>
            </button>
            <button type="button" className="ghost dock-btn" aria-expanded={drawer && panel === "chats"} onClick={() => { setSettings(false); setPanel("chats"); setDrawer(true); loadChats(); }}>
              <Icon name="send" size={18} /><span className="dl-long">Chats</span><span className="dl-short">Chats</span>
            </button>
            <button type="button" className="ghost dock-btn" aria-expanded={drawer && panel === "goals"} onClick={() => openView("goals")}>
              <Icon name="flag" size={18} /><span className="dl-long">My goals</span><span className="dl-short">Goals</span>
            </button>
            <button type="button" className="dock-gear2" aria-label="Settings" title="Settings" onClick={() => { setPanel(""); setSettings(true); setDrawer(true); }}>
              <Icon name="gear" size={22} />
            </button>
          </div>
          {refineRid && (
            <div className="refine-tag small" role="status">
              <span className="grow">Changing the chart on screen. Try: <i>as a line chart</i> · <i>last 12 months</i> · <i>only groceries</i> · <i>make food 2000</i></span>
              <button type="button" className="linklike small" onClick={() => setRefineRid(null)}>Cancel</button>
            </div>
          )}
          <form className="composer" onSubmit={onSubmit}>
            <div className="attach">
              <button type="button" className="ghost ic" aria-label="Add a file or photo" aria-haspopup="menu" aria-expanded={attach} title="Add a file or photo" onClick={() => setAttach((a) => !a)}>
                <Icon name="clip" size={20} />
              </button>
              {attach && (
                <>
                  <div className="attach-scrim" onClick={() => setAttach(false)} aria-hidden="true" />
                  <div className="attach-menu" role="menu" aria-label="Add">
                    <button type="button" role="menuitem" className="ghost" onClick={() => { setAttach(false); fileRef.current?.click(); }}><Icon name="clip" size={18} /> Upload file</button>
                    <button type="button" role="menuitem" className="ghost" onClick={() => { setAttach(false); photoRef.current?.click(); }}><Icon name="camera" size={18} /> Take photo</button>
                    <button type="button" role="menuitem" className="ghost" onClick={() => {
                      setAttach(false); setSettings(false); setSec("docs"); setDrawer(true);
                      setTimeout(() => document.querySelector(".room .samples")?.scrollIntoView({ block: "start", behavior: "smooth" }), 120);
                    }}><Icon name="pdf" size={18} /> Sample documents</button>
                  </div>
                </>
              )}
              <input ref={fileRef} className="sr" type="file" accept="application/pdf,image/*" aria-label="Upload file" tabIndex={-1}
                onChange={(e) => { const f = e.target.files?.[0]; if (f) sendFile(f); e.target.value = ""; }} />
              <input ref={photoRef} className="sr" type="file" accept="image/*" capture="environment" aria-label="Take photo" tabIndex={-1}
                onChange={(e) => { const f = e.target.files?.[0]; if (f) sendFile(f); e.target.value = ""; }} />
            </div>
            <input ref={inputRef} value={input} onChange={(e) => setInput(e.target.value)} placeholder={narrow ? "Ask about your money..." : "Ask anything about your finances..."}
              aria-label="Message" enterKeyHint="send" />
            <MicButton token={token} disabled={busy} onText={(t) => { setInput((v) => (v.trim() ? `${v.trim()} ${t}` : t)); setTimeout(() => inputRef.current?.focus(), 50); }} />
            <button className="send" aria-label="Send" title="Send" disabled={busy || !input.trim()}><span className="send-text">Send</span><Icon name="send" size={20} /></button>
          </form>
          <Footer dock />
        </section>
        {wide && !stageOn && (
          <aside className={`panel visual show${sideFlash ? " flash" : ""}`} aria-label="Result">
            {sideMsg !== null && msgs[sideMsg] ? (
              <>
                <div className="visual-head">
                  <strong className="grow brk">{msgs[sideMsg].question ?? "Result"}</strong>
                  <button className="ghost ic" aria-label="Close result" title="Close" onClick={() => setSideMsg(null)}><Icon name="cross" size={20} /></button>
                </div>
                <div className="visual-body" ref={setSideEl} />
              </>
            ) : (
              <SideEmpty state={botState} reminders={watches.filter((w) => w.status === "confirmed")} facts={facts}
                onRemove={removeWatch} onEdit={() => { setSettings(true); setDrawer(true); }} />
            )}
          </aside>
        )}
      </div>
      {toast && (
        <div className="toast" role="status">
          <span>{toast.text}</span>
          <button type="button" className="mini" onClick={showNewWidget}>Show</button>
          <button type="button" className="linklike ic" aria-label="Dismiss" onClick={() => setToast(null)}><Icon name="cross" size={16} /></button>
        </div>
      )}
      {built && !pa && !ev && <BuildSheet target={built} token={token} onClose={() => setBuilt(null)} onShowBookings={(title, ids) => { setBuilt(null); setEv({ title, ids }); }} />}
      {onb && prof.profile && !pa && (
        <ProfileFlow profile={prof.profile} onClose={() => setOnb("")}
          onSave={async (a) => { await prof.save(a); loadLog(); setInsVersion((v) => v + 1); }}
          onSkip={prof.skip} />
      )}
      {ev && !pa && <EvidenceSheet ev={ev} token={token} onClose={() => setEv(null)} />}
      {pa && (
        <>
          <ActionSheet key={pa.id} pa={pa} token={token} onClose={() => setPa(null)} onEdit={prefill}
            onResolved={(s) => resolved(pa.id, s, pa.kind)} evidence={setEv} />
          {ev && <EvidenceSheet ev={ev} token={token} onClose={() => setEv(null)} />}
        </>
      )}
    </div>
  );
}

const OVERVIEW_KINDS: InsightKind[] = ["unusual", "changed", "goal", "checkin"];
const ASKED_KINDS = OVERVIEW_KINDS;

type StageStep = "color" | "swiss" | "more" | "style" | "focus" | "ask";
const STAGE_STEPS: StageStep[] = ["color", "swiss", "more", "style", "focus", "ask"];
const STAGE_SAY: Record<StageStep, string> = {
  color: "Hi, I’m Trustli – your private money assistant inside your bank. Pick my colour.",
  swiss: "What you tell me stays in Switzerland, inside your bank.",
  more: "Want to personalise more?",
  style: "Short answers, or more detail with charts?",
  focus: "What do you care about most?",
  ask: START_ASK,
};
function Stage({ onColor, onPrefs, onFinish, onAskStep }: {
  onColor: (id: string) => void; onPrefs: (p: { style: "short" | "rich"; focus?: string }) => void; onFinish: (starter: string | null) => void; onAskStep: () => void;
}) {
  const [step, setStep] = useState<StageStep>("color");
  const [picked, setPicked] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [style, setStyle] = useState<"short" | "rich">("short");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  useEffect(() => {
    if (step !== "swiss") return;
    const t = setTimeout(() => setStep("more"), 3400);
    return () => clearTimeout(t);
  }, [step]);
  useEffect(() => { if (step === "ask") onAskStep(); }, [step]); // eslint-disable-line react-hooks/exhaustive-deps
  const pick = (id: string) => {
    if (picked) return;
    setPicked(true); onColor(id);
    timer.current = setTimeout(() => { setPicked(false); setStep("swiss"); }, 650);
  };
  const finish = (id: string | null) => {
    if (leaving) return;
    setLeaving(true);
    timer.current = setTimeout(() => onFinish(id), 300);
  };
  const done = (s: "short" | "rich", focus?: string) => { onPrefs({ style: s, focus }); setStep("ask"); };
  const bot: BotState = picked ? "happy" : step === "ask" ? "wink" : "calm";
  const opts: Record<StageStep, ReactNode> = {
    color: (
      <div className="dots" role="group" aria-label="Assistant colour">
        {ASSISTANT_COLORS.map((c) => (
          <button key={c.id} type="button" className="dotsw" aria-label={c.label} title={c.label} aria-pressed={false} disabled={picked} onClick={() => pick(c.id)}>
            <i style={{ background: c.hex }} />
          </button>
        ))}
      </div>
    ),
    swiss: <button type="button" className="sc" onClick={() => setStep("more")}>Good to know</button>,
    more: (
      <>
        <button type="button" className="sc" onClick={() => setStep("style")}>Yes, ask me a few things</button>
        <button type="button" className="sc" onClick={() => done("short")}>No, keep it simple</button>
      </>
    ),
    style: (
      <>
        <button type="button" className="sc" onClick={() => { setStyle("short"); setStep("focus"); }}>Short and simple</button>
        <button type="button" className="sc" onClick={() => { setStyle("rich"); setStep("focus"); }}>Detailed, with charts</button>
        <button type="button" className="linklike small stage-skip2" onClick={() => setStep("focus")}>Skip</button>
      </>
    ),
    focus: (
      <>
        {([["saving", "Saving"], ["bills", "Bills"], ["goals", "Goals"]] as const).map(([id, l]) => (
          <button key={id} type="button" className="sc" onClick={() => done(style, id)}>{l}</button>
        ))}
        <button type="button" className="linklike small stage-skip2" onClick={() => done(style)}>Skip</button>
      </>
    ),
    ask: <>{STARTERS.map((o) => <button key={o.id} type="button" className="sc" onClick={() => finish(o.id)}>{o.label}</button>)}</>,
  };
  return (
    <div className={`stage${leaving ? " leaving" : ""}`} role="region" aria-label="Meet Trustli">
      <button type="button" className="linklike stage-skip" onClick={() => finish(null)}>Skip</button>
      <div className="stage-inner">
        <TrustBot state={bot} size={160} title="Trustli" />
        <div className="stage-col">
          <div className="bubble">
            <div className="stage-stack">
              {STAGE_STEPS.map((s) => (
                <p key={s} className={`stage-say${s === step ? " on" : ""}`} aria-hidden={s !== step}>
                  {s === "swiss" && <SwissCross size={16} />}{STAGE_SAY[s]}
                </p>
              ))}
            </div>
          </div>
          <div className="stage-stack stage-opts-stack">
            {STAGE_STEPS.map((s) => (
              <div key={s} className={`stage-opts${s === step ? " on" : ""}`} inert={s !== step} aria-hidden={s !== step}>{opts[s]}</div>
            ))}
          </div>
        </div>
      </div>
      <p className="sr-only" aria-live="polite">{STAGE_SAY[step]}</p>
    </div>
  );
}

function SideEmpty({ state, reminders, facts, onRemove, onEdit }: {
  state: BotState; reminders: LogEntry[]; facts: string[]; onRemove: (id: string) => void; onEdit: () => void;
}) {
  const [confirm, setConfirm] = useState("");
  return (
    <div className="side-empty">
      <div className="side-bot">
        <TrustBot state={state} size={120} title="Trustli" />
        <p className="side-line">Ask me something &ndash; results appear here.</p>
      </div>
      {reminders.length > 0 && (
        <section className="side-sec" aria-label="Your alerts">
          <h3>Your alerts</h3>
          <ul>
            {reminders.map((w) => (
              <li key={w.id}>
                <span className="grow brk">{w.title}</span>
                {confirm === w.id ? (
                  <span className="abtns">
                    <button className="mini" onClick={() => { setConfirm(""); onRemove(w.id); }}>Remove</button>
                    <button className="mini ghost" onClick={() => setConfirm("")}>Keep</button>
                  </span>
                ) : (
                  <button className="mini ghost" aria-label={`Remove alert: ${w.title}`} onClick={() => setConfirm(w.id)}>Remove</button>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      {facts.length > 0 && (
        <section className="side-sec" aria-label="What I know about you">
          <div className="side-sec-head"><h3>What I know about you</h3><button className="linklike small" onClick={onEdit}>Edit in Settings</button></div>
          <ul>{facts.slice(0, 5).map((f, i) => <li key={i}><span className="grow brk">{f.replace(/^[A-Za-z ]+: /, "")}</span></li>)}</ul>
        </section>
      )}
    </div>
  );
}

function askIntent(text: string): string {
  return /gets? tight|low balance|before payday|running low/i.test(text) ? "watch:balance_below" : text.trim().toLowerCase();
}
function dedupeAsks(asks: { label: string; ask: string }[], chips: FollowUp["chips"]): { label: string; ask: string }[] {
  const taken = new Set<string>();
  for (const c of chips) {
    if (c.watch) taken.add(c.watch.type === "balance_below" ? "watch:balance_below" : `watch:${String(c.watch.type)}`);
    if (c.ask) taken.add(askIntent(c.ask));
  }
  return asks.filter((n) => !taken.has(askIntent(n.ask)) && !taken.has(askIntent(n.label)));
}

function FollowUpQuestion({ fu, extra = [], onExtra, onSkip, onRemember, onPrefill, onWatch, onAsk, onAct }: {
  onAct?: (act: Record<string, unknown>) => void;
  fu: FollowUp; extra?: { label: string; ask: string }[]; onExtra?: (text: string) => void; onSkip: () => void; onRemember: (text: string) => void; onPrefill: (text: string) => void; onWatch: (rule: Record<string, unknown>, note?: string) => void; onAsk: (text: string, intent?: string) => void;
}) {
  return (
    <div className="fup" role="group" aria-label="A question about you">
      <p className="small">{fu.text}</p>
      <div className="row">
        {fu.chips.map((c) => (
          <button key={c.label} className="ghost mini" onClick={() => (c.dismiss ? onSkip() : c.act ? onAct?.(c.act) : c.watch ? onWatch(c.watch, c.note) : c.ask ? onAsk(c.ask, c.intent) : c.remember ? onRemember(c.remember) : onPrefill(c.prefill ?? ""))}>{c.label}</button>
        ))}
        {extra.map((n) => <button key={n.label} className="ghost mini" onClick={() => onExtra?.(n.ask)}>{n.label}</button>)}
      </div>
    </div>
  );
}

function Answer({ reply, token, setEv, docTitle, askDoc, choose, onPin, onRefine, legacyPinned, onLegacyPin, showCharts, wide, sideEl, sideActive, onAsk, onReview, extra }: {
  extra?: ReactNode;
  onAsk: (text: string, opts?: { intent?: string; recipe_id?: string; context?: Record<string, string> }) => void; onReview: (pa: PendingAction) => void;
  showCharts: boolean; wide: boolean; sideEl: HTMLElement | null; sideActive: boolean;
  reply: AgentReply; token: string; setEv: (e: Evidence) => void; docTitle: (id: string) => string | undefined; askDoc: (id: string) => void; choose: (pattern: string, category: string, label: string) => void;
  onPin: () => void; onRefine: () => void; legacyPinned: boolean; onLegacyPin: () => void;
}) {
  const [live, setLive] = useState<{ spec: SpecNode; figures: Figure[]; basedOn: AgentReply["basedOn"] } | null>(null);
  const [params, setParams] = useState<Record<string, number>>(() => collectSliders(reply.spec));
  const [updating, setUpdating] = useState(false);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState(showCharts);
  const seq = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const spec = live?.spec ?? reply.spec;
  const figures = live?.figures ?? reply.figures;
  const basedOn = live?.basedOn ?? reply.basedOn;

  function setParam(name: string, value: number) {
    const next = { ...params, [name]: value };
    setParams(next);
    if (!reply.recipeId) return;
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(async () => {
      const n = ++seq.current;
      setUpdating(true); setErr("");
      try {
        const raw = await api<any>(`/api/recipes/${encodeURIComponent(reply.recipeId!)}/run`, token, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ params: next }),
        });
        if (n !== seq.current) return;
        const r = normalizeReply(raw);
        if (r.spec) setLive({ spec: r.spec, figures: r.figures, basedOn: r.basedOn ?? basedOn });
      } catch (e) {
        if (n === seq.current) setErr(friendlyError(e));
      } finally { if (n === seq.current) setUpdating(false); }
    }, 250);
  }

  const hasCh = hasChart(spec);
  const base: GenCtx = {
    figs: new Map(figures.map((f) => [f.id, f])),
    evidence: setEv, params, setParam, docTitle, askDoc, choose, chartsOpen: false, token, ask: onAsk, review: onReview,
  };
  const ctx: GenCtx = { ...base, chartsOpen: showCharts, chartOpen: open, onChartToggle: setOpen, hideSliders: hasCh && !open && !showCharts };
  const inSide = wide && sideActive && !!sideEl;

  const hasIds = !!basedOn?.booking_ids.length;
  const canOpen = !!basedOn?.movements_path && inFrame();
  function showTransactions() {
    if (!basedOn) return;
    if (basedOn.movements_path && navigateEbanking(basedOn.movements_path)) return;
    if (hasIds) setEv({ title: `Based on ${basedOn.count} transactions`, ids: basedOn.booking_ids });
  }
  const openLabel = hasIds ? "Show transactions" : basedOn?.movements_path?.startsWith("/payments") ? "Open pending payments" : "Open in e-banking";

  const buttons = (
    <div className="btns">
      {spec && <button onClick={onPin}><Icon name="plus" size={16} /> Add to dashboard</button>}
      {reply.legacy && !spec && <button onClick={onLegacyPin}>{legacyPinned ? "Remove" : "Save in My room"}</button>}
      {(reply.legacy || hasCh) && <button className="ghost" onClick={onRefine}>Refine chart</button>}
    </div>
  );

  const body = (
    <div className="card inner" aria-busy={updating}>
      {spec ? <Gen node={spec} c={ctx} /> : reply.legacy && (
        <>
          <strong>{reply.legacy.title}</strong>
          <LegacyChart spec={reply.legacy} />
        </>
      )}
      {updating && <span className="muted small">Updating...</span>}
      {err && <span className="warn small">{err}</span>}
      {basedOn && basedOn.count > 0 && (
        <p className="based small">
          Based on {basedOn.count} {basedOn.count === 1 ? "transaction" : "transactions"} <span aria-hidden="true">&middot;</span>{" "}
          {(hasIds || canOpen) && <button className="linklike small" onClick={showTransactions}>{openLabel}</button>}
        </p>
      )}
      {!hasGoal(spec) && buttons}
      {(hasGoal(spec) || hasPlanner(spec)) && (
        <details className="rdetails side-how">
          <summary className="rsum" aria-label="Checked – show how this result was made"><Icon name="check" size={14} /><span>Checked</span></summary>
          <HowSteps reply={reply} />
        </details>
      )}
      {extra}
    </div>
  );
  if (wide) return inSide ? createPortal(body, sideEl!) : null;
  return body;
}

type Egress = { allowed: { host: string; calls: number }[]; blocked?: { host: string; calls: number }[] };

function Footer({ corner = false, dock = false }: { corner?: boolean; dock?: boolean }) {
  const [eg, setEg] = useState<Egress | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (open) api<Egress>("/api/egress", null).then(setEg).catch(() => setEg(null));
  }, [open]);
  return (
    <footer className={dock ? "foot dock-foot" : corner ? "foot corner" : "foot"}>
      <button className={dock ? "trustline dock-trust" : corner ? "trustline" : "linklike"} onClick={() => setOpen(!open)} aria-expanded={open} title="Your data stays inside your bank. Tap to see where data goes." aria-label="Your data stays inside your bank. Show where data goes.">
        <SwissCross size={14} /><span className="tl-long">Your data stays inside your bank</span><span className="tl-short" aria-hidden="true">Data stays in the bank</span>
      </button>
      {open && (
        <div className="egress small">
          {eg ? (
            <>
              <div>Allowed hosts: {eg.allowed.map((h) => `${h.host} (${h.calls} calls)`).join(", ") || "none"}</div>
              <div>Blocked: {eg.blocked?.length ? eg.blocked.map((h) => `${h.host} (${h.calls})`).join(", ") : "none"}</div>
            </>
          ) : "Egress report unavailable."}
        </div>
      )}
    </footer>
  );
}
