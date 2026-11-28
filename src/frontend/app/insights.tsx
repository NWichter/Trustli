"use client";

import { Fragment, useCallback, useEffect, useState, type ReactNode } from "react";
import { Icon, type Evidence } from "./components";
import { ApiError, api, figText, inFrame, navigateEbanking, type Figure, type PendingAction } from "./lib";

export type InsightKind = "unusual" | "changed" | "goal" | "product" | "checkin";
export type Insight = {
  id: string;
  kind: InsightKind;
  title: string;
  text: string;
  figures: Figure[];
  product?: { id: string; name: string; tagline: string; facts: string[]; disclaimer: string; issuer: string } | null;
  actions: ("advisor" | "budget" | "watch")[];
  watch?: { rule: { type: string; period: string; amount: number; label: string }; text: string } | null;
};
type InsightsResponse = { items?: Insight[]; profile_used?: string[]; generated_by?: string };

const KIND_LABEL: Record<InsightKind, string> = {
  unusual: "Unusual spending",
  changed: "What changed",
  goal: "Your goal",
  product: "From your bank",
  checkin: "Spending check-in",
};

const MAX_CARDS = 3;

export function renderFootnotes(text: string, figures: Figure[], onEvidence: (ev: Evidence) => void): ReactNode[] {
  const figs = new Map(figures.map((f) => [f.id, f]));
  const parts = text.split(/(\[F\d+\])/g);
  return parts.map((part, i) => {
    const f = figs.get(part.slice(1, -1));
    const next = parts[i + 1] ? figs.get(parts[i + 1].slice(1, -1)) : undefined;
    if (!f) {
      if (!next) return <Fragment key={i}>{part}</Fragment>;
      const t = figText(next);
      const cut = part.replace(/\(?\s*$/, "");
      return <Fragment key={i}>{cut.trimEnd().endsWith(t) ? cut.trimEnd().slice(0, -t.length) : part}</Fragment>;
    }
    const ids = f.source_booking_ids ?? [];
    if (!ids.length && !f.source_document) return <b key={i}>{figText(f)}</b>;
    return (
      <button key={i} className="chip" onClick={() => onEvidence({ title: f.label, valueText: figText(f), ids, document: f.source_document })}>
        {figText(f)}<sup>{f.id.replace("F", "")}</sup>
      </button>
    );
  });
}

export function InsightsBlock({ token, version, onEvidence, onReview, kinds, emptyText, onLoaded }: {
  token: string;
  version?: unknown;
  onEvidence: (ev: Evidence) => void;
  onReview: (pa: PendingAction) => void;
  kinds?: InsightKind[];
  emptyText?: string;
  onLoaded?: (items: Insight[]) => void;
}) {
  const [items, setItems] = useState<Insight[] | null>(null);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [busyId, setBusyId] = useState("");
  const [slow, setSlow] = useState(false);

  const load = useCallback(() => {
    let live = true;
    api<InsightsResponse>("/api/insights", token)
      .then((r) => {
        if (!live) return;
        const list = (Array.isArray(r.items) ? r.items.filter((x) => x && x.id && x.title) : []).filter((x) => !kinds || kinds.includes(x.kind));
        setItems(list);
        onLoaded?.(list);
      })
      .catch(() => { if (live) setItems([]); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);
  useEffect(() => load(), [load, version]);
  useEffect(() => {
    const t = setTimeout(() => setSlow(true), 800);
    return () => clearTimeout(t);
  }, []);

  const hide = (id: string) => setHidden((h) => new Set(h).add(id));

  function dismiss(it: Insight) {
    hide(it.id);
    api("/api/metrics/event", token, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ event: it.kind === "product" ? "product_cards_dismissed" : "insights_dismissed", kind: it.kind }),
    }).catch(() => {});
  }

  function mute(id: string) {
    hide(id);
    api(`/api/insights/${encodeURIComponent(id)}/mute`, token, { method: "POST" }).catch(() => {});
  }

  async function advisor(it: Insight) {
    setBusyId(it.id);
    try {
      const pa = await api<PendingAction>("/api/actions", token, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: "advisor_handoff", note: it.title }),
      });
      onReview(pa);
    } catch { /* stay quiet, the card remains */ }
    finally { setBusyId(""); }
  }

  async function checkin(it: Insight) {
    if (!it.watch) return;
    setBusyId(it.id);
    try {
      const pa = await api<PendingAction>("/api/actions", token, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: "create_watch", rule: it.watch.rule, text: it.watch.text }),
      });
      onReview(pa);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) hide(it.id);
    } finally { setBusyId(""); }
  }

  if (items === null) {
    if (!slow) return null;
    return <div className="insights" aria-hidden="true"><div className="insight skeleton" /></div>;
  }
  const shown = items.filter((x) => !hidden.has(x.id)).slice(0, MAX_CARDS);
  if (!shown.length) return emptyText ? <p className="muted small insights-empty">{emptyText}</p> : null;

  return (
    <section className="insights inline" aria-label="Overview">
      {shown.map((it) => (
        <article key={it.id} className={`insight ${it.kind}`} aria-label={it.title}>
          <div className="insight-top">
            <span className="insight-kind">{KIND_LABEL[it.kind] ?? "Insight"}</span>
            <button className="ghost ic insight-x" aria-label={`Dismiss: ${it.title}`} title="Dismiss" onClick={() => dismiss(it)}><Icon name="cross" size={16} /></button>
          </div>
          <h3 className="insight-title">{it.title}</h3>
          <p className="insight-text">{renderFootnotes(it.text, it.figures ?? [], onEvidence)}</p>
          {it.kind === "product" && it.product && (
            <div className="insight-product">
              <div><strong>{it.product.name}</strong></div>
              {it.product.tagline && <div className="muted small">{it.product.tagline}</div>}
              {it.product.facts?.length > 0 && <ul className="insight-facts small">{it.product.facts.map((f, i) => <li key={i}>{f}</li>)}</ul>}
              {it.product.disclaimer && <p className="insight-disc">{it.product.disclaimer}{it.product.issuer ? ` ${it.product.issuer}` : ""}</p>}
            </div>
          )}
          <div className="insight-btns">
            {it.actions?.includes("advisor") && (
              <button className="mini ghost" disabled={busyId === it.id} onClick={() => advisor(it)}>Talk to an advisor</button>
            )}
            {it.actions?.includes("watch") && it.watch && (
              <button className="mini ghost" disabled={busyId === it.id} onClick={() => checkin(it)}>Set up check-in</button>
            )}
            {it.actions?.includes("budget") && inFrame() && (
              <button className="mini ghost" onClick={() => navigateEbanking("/dashboard")}>Open budget</button>
            )}
            <button className="linklike small" onClick={() => mute(it.id)}>{it.kind === "product" ? "Not interested" : "Don't show again"}</button>
          </div>
        </article>
      ))}
    </section>
  );
}
