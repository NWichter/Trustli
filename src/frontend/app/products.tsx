"use client";

import { useState } from "react";
import type { Evidence } from "./components";
import { renderFootnotes } from "./insights";
import { api, type PendingAction, type ProductCard } from "./lib";

export function ProductCards({ items, token, recipeId, onEvidence, onReview }: {
  items: ProductCard[]; token: string; recipeId?: string | null;
  onEvidence: (ev: Evidence) => void; onReview: (pa: PendingAction) => void;
}) {
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState("");
  const shown = items.filter((p) => !hidden.has(p.id));
  if (!shown.length) return null;

  async function advisor(p: ProductCard) {
    setBusy(p.id);
    try {
      const pa = await api<PendingAction>("/api/actions", token, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: "advisor_handoff", recipe_id: p.recipe_id ?? recipeId ?? undefined, note: p.advisor_note || p.name }),
      });
      onReview(pa);
    } catch { /* the card stays */ }
    finally { setBusy(""); }
  }
  function mute(p: ProductCard) {
    setHidden((h) => new Set(h).add(p.id));
    api(`/api/insights/${encodeURIComponent("product:" + p.id)}/mute`, token, { method: "POST" }).catch(() => {});
  }

  return (
    <div className="bank-cards" role="group" aria-label="From your bank">
      {shown.map((p) => (
        <article key={p.id} className="bank-card" aria-label={p.name}>
          <span className="insight-kind">From your bank</span>
          <h3 className="insight-title">{p.name}</h3>
          {p.tagline && <p className="muted small">{p.tagline}</p>}
          {p.text && <p className="small">{renderFootnotes(p.text, p.figures ?? [], onEvidence)}</p>}
          {p.facts?.length > 0 && <ul className="insight-facts small">{p.facts.map((f, i) => <li key={i}>{f}</li>)}</ul>}
          <p className="insight-disc">{p.disclaimer} {p.issuer}</p>
          <div className="insight-btns">
            <button className="mini ghost" disabled={busy === p.id} onClick={() => advisor(p)}>Look at this with an advisor</button>
            <button className="linklike small" onClick={() => mute(p)}>Not interested</button>
          </div>
        </article>
      ))}
    </div>
  );
}
