"use client";

import { useEffect, useRef, useState } from "react";
import { Icon, type Evidence } from "./components";
import { api, ebankingUrl, friendlyError, humanDates, inFrame, isBusy, navigateEbanking, widgetsChanged, type PendingAction } from "./lib";

export type ActionState = "pending" | "confirmed" | "cancelled" | "expired";

const KIND_LABEL: Record<string, string> = {
  pin_widget: "Add to dashboard",
  create_dashboard: "New dashboard",
  update_dashboard: "Change dashboard",
  payment_proposal: "Payment proposal",
  delete_document: "Delete document",
  save_rule: "Save rule",
  web_search: "Web search",
  advisor_handoff: "Advisor handoff",
  create_watch: "New watch",
  pin_alerts_widget: "Alerts on dashboard",
  save_memory: "Remember",
  set_overview: "Overview on entry",
};
export const kindLabel = (k: string) => KIND_LABEL[k] ?? k.replace(/_/g, " ");

export function docLabel(name: string): string {
  const n = name.toLowerCase();
  const who = /zahnarzt|dentist|dental/.test(n) ? "Dentist " : /arzt|doctor|spital|hospital/.test(n) ? "Doctor's " : /steuer|tax/.test(n) ? "Tax " : "";
  if (/mahnung|reminder|zahlungserinnerung/.test(n)) return `${who}reminder letter`.replace(/^./, (c) => c.toUpperCase());
  if (/rechnung|invoice|bill/.test(n)) return `${who}invoice`.replace(/^./, (c) => c.toUpperCase());
  if (/lohn|payslip|salary/.test(n)) return "Payslip";
  if (/police|polic|versicherung|insurance/.test(n)) return "Insurance policy";
  if (/\.(pdf|jpe?g|png|heic|webp)$/.test(n)) return "Your uploaded document";
  return name;
}

export function ActionSheet({ pa, token, onClose, onEdit, onResolved, evidence }: {
  pa: PendingAction;
  token: string;
  onClose: () => void;
  onEdit: (text: string) => void;
  onResolved: (state: ActionState, openPath?: string | null) => void;
  evidence: (ev: Evidence) => void;
}) {
  const [busy, setBusy] = useState<"" | "confirm" | "cancel">("");
  const [err, setErr] = useState("");
  const [retry, setRetry] = useState<"" | "confirm" | "cancel">("");
  const [done, setDone] = useState<{ state: ActionState; path?: string | null; status?: string } | null>(null);
  const first = useRef<HTMLButtonElement>(null);
  const box = useRef<HTMLElement>(null);
  const expired = !!pa.expires_at && Date.parse(pa.expires_at) < Date.now();
  useEffect(() => { first.current?.focus({ preventScroll: true }); if (box.current) box.current.scrollTop = 0; }, []);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);

  const notes: { n: number; key: string; ev: Evidence; text: string }[] = [];
  const fields = (pa.fields ?? []).map((f) => {
    const ids = f.source?.booking_ids ?? [];
    const doc = f.source?.document ?? null;
    let n = 0;
    if (ids.length || doc) {
      const key = `${doc ?? ""}|${[...ids].sort().join(",")}`;
      const seen = notes.find((x) => x.key === key);
      if (seen) n = seen.n;
      else {
        n = notes.length + 1;
        const text = doc ? `From the ${docLabel(doc).replace(/^Your /, "").replace(/^./, (c) => c.toLowerCase())}${ids.length ? ` and ${ids.length} ${ids.length === 1 ? "booking" : "bookings"}` : ""}` : `${ids.length} ${ids.length === 1 ? "booking" : "bookings"}`;
        notes.push({ n, key, ev: { title: doc ? docLabel(doc) : f.label, valueText: f.value, ids, document: doc }, text });
      }
    }
    return { ...f, n };
  });
  const docNames = new Set((pa.fields ?? []).map((f) => f.source?.document).filter(Boolean) as string[]);
  const used = [...new Set((pa.data_used ?? []).map((d) => (docNames.has(d) || /\.(pdf|jpe?g|png|heic|webp)$/i.test(d) ? docLabel(d) : d)))];

  async function confirm() {
    setBusy("confirm"); setErr(""); setRetry("");
    try {
      const r = await api<{ status?: string; result?: unknown; open_path?: string | null }>(`/api/actions/${encodeURIComponent(pa.id)}/confirm`, token, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token: pa.token }),
      });
      const path = r.open_path ?? null;
      if (/^(pin_widget|pin_alerts_widget|create_dashboard|update_dashboard)$/.test(pa.kind) || path?.startsWith("/dashboard")) {
        widgetsChanged(path?.match(/\/dashboard\/([A-Za-z0-9-]+)/)?.[1] ?? null);
      }
      const wid = pa.kind === "pin_widget" ? (r.result as { widget_id?: string } | undefined)?.widget_id : undefined;
      if (path) navigateEbanking(wid && /^[A-Za-z0-9_-]+$/.test(wid) ? `${path}?highlight=${wid}` : path);
      setDone({ state: "confirmed", path, status: r.status });
      onResolved("confirmed", path);
    } catch (e) {
      setErr(friendlyError(e)); if (isBusy(e)) setRetry("confirm");
    } finally { setBusy(""); }
  }

  async function cancel() {
    setBusy("cancel"); setErr(""); setRetry("");
    try {
      await api(`/api/actions/${encodeURIComponent(pa.id)}/cancel`, token, { method: "POST" });
      onResolved("cancelled");
      onClose();
    } catch (e) {
      setErr(friendlyError(e)); if (isBusy(e)) setRetry("cancel");
    } finally { setBusy(""); }
  }

  return (
    <>
      <div className="scrim" onClick={onClose} />
      <section ref={box} className="sheet asheet" role="dialog" aria-modal="true" aria-label={pa.title}>
        <div className="sheet-head">
          <div>
            <div className="muted small">{kindLabel(pa.kind)} - needs your confirmation</div>
            <h2 className="atitle">{pa.title}</h2>
          </div>
          {!done && <button className="ghost" onClick={onClose} aria-label="Close">Close</button>}
        </div>

        {done ? (
          <div className={`adone ${done.state}`}>
            <p><Icon name={done.state === "confirmed" ? "check" : "cross"} size={18} /> <strong>{done.state === "confirmed" ? "Done" : "Cancelled, nothing was changed"}</strong></p>
            {done.state === "confirmed" && pa.kind === "payment_proposal" && <p className="small">The payment was prefilled in e-banking. You still have to execute it there.</p>}
            {done.state === "confirmed" && done.path && !inFrame() && ebankingUrl(done.path) && <p className="small">Opens in your e-banking: <a href={ebankingUrl(done.path)!} target="_blank" rel="noreferrer">Open in e-banking</a></p>}
            {done.state === "confirmed" && done.path && inFrame() && <button className="ghost" onClick={() => navigateEbanking(done.path!)}>Open in e-banking</button>}
            <button onClick={onClose}>Close</button>
          </div>
        ) : (
          <>
            {fields.length > 0 && (
              <dl className="afields">
                {fields.map((f, i) => (
                  <div key={i}>
                    <dt>{f.label}</dt>
                    <dd>{humanDates(f.value)}{f.n > 0 && <sup className="fn">{f.n}</sup>}</dd>
                  </div>
                ))}
              </dl>
            )}
            {(pa.before || pa.after) && (
              <div className="ba">
                <div><span className="muted small">Before</span><div>{pa.before || "nothing"}</div></div>
                <span className="g-arrow" aria-hidden="true"><Icon name="chev" /></span>
                <div><span className="muted small">After</span><div>{pa.after || "nothing"}</div></div>
              </div>
            )}
            {notes.length > 0 && (
              <ol className="notes small">
                {notes.map((n) => (
                  <li key={n.n}><sup className="fn">{n.n}</sup> {n.text} <button className="linklike small" onClick={() => evidence(n.ev)}>Show</button></li>
                ))}
              </ol>
            )}
            <div className="abadges">
              {pa.kind === "payment_proposal"
                ? <span className="badge">Prefills the form only, you pay in e-banking</span>
                : <span className={`badge ${pa.reversible ? "ok" : "warn"}`}>{pa.reversible ? "Can be undone" : "Cannot be undone"}</span>}
              {used.map((d) => <span key={d} className="badge">{d}</span>)}
            </div>
            {pa.note && <p className="small anote">{pa.note}</p>}
            {expired && <p className="warn small">This request expired. Ask again to get a fresh one.</p>}
            {err && (
              <p className="warn small" role="alert">
                {err}{" "}
                {retry && <button className="ghost mini" onClick={retry === "confirm" ? confirm : cancel} disabled={!!busy}>Try again</button>}
              </p>
            )}
            <div className="abtns">
              <button ref={first} onClick={confirm} disabled={!!busy || expired}>{busy === "confirm" ? "Saving..." : pa.kind === "save_memory" ? "Save" : "Confirm"}</button>
              <button className="ghost" onClick={() => { onEdit(pa.kind === "create_watch" ? "Tell me if my balance falls below CHF " : `Change this: ${pa.title}. `); onClose(); }} disabled={!!busy}>Edit</button>
              <button className="ghost" onClick={cancel} disabled={!!busy}>{busy === "cancel" ? "Cancelling..." : pa.kind === "save_memory" ? "Don't save" : "Cancel"}</button>
            </div>
          </>
        )}
      </section>
    </>
  );
}

export type LogEntry = { id: string; kind: string; title: string; status: string; at?: string };

export function normalizeLog(raw: unknown): LogEntry[] {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const r: any = raw;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const list: any[] = Array.isArray(r) ? r : Array.isArray(r?.items) ? r.items : Array.isArray(r?.actions) ? r.actions : [];
  return list.map((a) => ({
    id: String(a.id ?? a.action_id ?? ""),
    kind: String(a.kind ?? ""),
    title: String(a.title ?? kindLabel(String(a.kind ?? "action"))),
    status: String(a.status ?? "pending"),
    at: a.confirmed_at ?? a.created_at ?? a.at ?? a.timestamp ?? undefined,
  })).filter((a) => a.id);
}
