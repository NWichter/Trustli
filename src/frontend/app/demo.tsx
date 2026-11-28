"use client";

import { Fragment, useEffect, useRef, useState } from "react";
import { Icon, type Evidence } from "./components";
import { api, figText, inFrame, type Figure } from "./lib";

export type DemoReminderData = {
  id: string; label: string; title: string; text: string; figures: Figure[];
  payee: string; amount: number; due_date: string; letter_sample: string | null;
};
type DemoState = { on: boolean; run?: string; fire_in?: number; shown?: boolean; closed?: boolean; reminder?: DemoReminderData | null };

export const DEMO = "latent-demo";
const REMIND_AFTER_MS = 10_000;

function delayFromUrl(): number | undefined {
  try {
    const v = Number(new URLSearchParams(window.location.search).get("demo_delay"));
    return Number.isFinite(v) && v > 0 ? v : undefined;
  } catch { return undefined; }
}

export async function startDemo(delay?: number) {
  const out = await api<{ run: string; delay: number }>("/api/demo/start", null, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ delay: delay ?? delayFromUrl() }),
  });
  try {
    Object.keys(localStorage).filter((k) => k.startsWith("trustroom.") && k !== "trustroom.visitor").forEach((k) => localStorage.removeItem(k));
  } catch { /* storage unavailable */ }
  return out;
}

/** The e-banking page (our injected script) asks the room to start or stop demo mode; only the parent window may. */
export function useDemoControl() {
  useEffect(() => {
    if (!inFrame()) return;
    const onMsg = (e: MessageEvent) => {
      const d = e.data;
      if (e.source !== window.parent || d?.protocol !== DEMO) return;
      const reply = (type: string, payload: object = {}) => window.parent.postMessage({ protocol: DEMO, type, payload }, "*");
      if (d.type === "start") {
        startDemo(Number(d.payload?.delay) > 0 ? Number(d.payload.delay) : undefined)
          .then((r) => reply("started", r))
          .catch((err: Error) => reply("start-failed", { message: err.message }));
      } else if (d.type === "stop") {
        api("/api/demo", null, { method: "DELETE" }).catch(() => {});
      }
    };
    window.addEventListener("message", onMsg);
    return () => window.removeEventListener("message", onMsg);
  }, []);
}

function Text({ text, figures, onEvidence }: { text: string; figures: Figure[]; onEvidence: (ev: Evidence) => void }) {
  const figs = new Map(figures.map((f) => [f.id, f]));
  const parts = text.split(/\s?(\[F\d+\])/g);
  const fig = (p: string | undefined) => (p ? figs.get(p.slice(1, -1)) : undefined);
  const show = (f: Figure) => onEvidence({ title: f.label, valueText: figText(f), ids: f.source_booking_ids ?? [], api: f.source_api, parts: f.parts });
  return (
    <>
      {parts.map((part, i) => {
        const f = fig(part);
        if (!f) {
          const next = fig(parts[i + 1]);
          const t = next ? figText(next) : "";
          return <Fragment key={i}>{t && part.endsWith(t) ? part.slice(0, -t.length) : part}</Fragment>;
        }
        const inline = (parts[i - 1] ?? "").endsWith(figText(f));
        return inline ? (
          <button key={i} className="chip" onClick={() => show(f)}>{figText(f)}<sup>{f.id.replace("F", "")}</sup></button>
        ) : (
          <button key={i} className="linklike fn" aria-label={`Source: ${f.label}, ${figText(f)}`} title={`${f.label}: ${figText(f)}`} onClick={() => show(f)}><sup>{f.id.replace("F", "")}</sup></button>
        );
      })}
    </>
  );
}

export function DemoReminder({ token, asks, hold, onEvidence, onPrepare, onLetter }: {
  token: string;
  asks: number;
  hold: boolean;
  onEvidence: (ev: Evidence) => void;
  onPrepare: (r: DemoReminderData) => Promise<void>;
  onLetter: (r: DemoReminderData) => void;
}) {
  const [st, setSt] = useState<DemoState | null>(null);
  const [due, setDue] = useState(false);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const bumped = useRef(false);
  const armedRun = useRef<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, [token]);

  useEffect(() => {
    let live = true;
    const t0 = Date.now();
    api<DemoState>("/api/demo", token).then((s) => {
      if (!live || !s.on || s.closed || !s.reminder) return;
      if (s.shown) { setSt(s); setDue(true); return; }
      if (asks === 0 || !s.run || armedRun.current === s.run) return;
      armedRun.current = s.run;
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => { setSt(s); setDue(true); }, Math.max(0, REMIND_AFTER_MS - (Date.now() - t0)));
    }).catch(() => {});
    return () => { live = false; };
  }, [token, asks]);

  useEffect(() => {
    if (!due || hold || open || !st?.reminder) return;
    setOpen(true);
    if (!st.shown) api("/api/demo/reminder", token, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ event: "shown", run: st.run }) }).catch(() => {});
    if (inFrame() && !bumped.current) {
      bumped.current = true;
      window.parent.postMessage({ protocol: DEMO, type: "reminder", payload: { id: st.reminder.id } }, "*");
    }
  }, [due, hold, open, st, token]);

  if (!open || !st?.reminder) return null;
  const r = st.reminder;
  const close = () => {
    setOpen(false); setSt(null);
    api("/api/demo/reminder", token, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ event: "closed", run: st.run }) }).catch(() => {});
  };
  const prepare = async () => {
    setBusy(true); setErr("");
    try { await onPrepare(r); close(); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  return (
    <div className="demo-rem">
      <article className="insight checkin" aria-label={r.title} role="status">
        <div className="insight-top">
          <span className="insight-kind"><Icon name="eye" size={14} /> {r.label}</span>
          <button className="ghost ic insight-x" aria-label="Later" title="Later" onClick={close}><Icon name="cross" size={16} /></button>
        </div>
        <p className="insight-text"><Text text={r.text} figures={r.figures} onEvidence={onEvidence} /></p>
        <div className="insight-btns">
          <button className="mini" disabled={busy} onClick={prepare}>{busy ? "Preparing..." : "Prepare the payment"}</button>
          {r.letter_sample && <button className="mini ghost" disabled={busy} onClick={() => { onLetter(r); close(); }}>Show the letter</button>}
          <button className="linklike small" onClick={close}>Later</button>
        </div>
        {err && <p className="muted small">Could not prepare it: {err}</p>}
      </article>
    </div>
  );
}
