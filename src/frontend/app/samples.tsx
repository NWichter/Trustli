"use client";

import { useCallback, useEffect, useState } from "react";
import { Icon } from "./components";
import { apiHeaders } from "./lib";

export type Variant = "pdf" | "photo";
export type Sample = {
  id: string; title: string; type: string; variants: Variant[]; added: Partial<Record<Variant, boolean>>;
  source?: string; source_label?: string;
};

const LABEL: Record<Variant, string> = { pdf: "Use PDF", photo: "Use as photo" };

export function Samples({ token, refreshKey, busy, onUse }: {
  token: string; refreshKey: number; busy: boolean; onUse: (s: Sample, v: Variant) => void;
}) {
  const [items, setItems] = useState<Sample[] | null>(null);
  const load = useCallback(() => {
    fetch("/api/samples", { headers: apiHeaders(token) })
      .then((r) => (r.ok ? r.json() : { items: [] }))
      .then((d) => setItems(d.items ?? []))
      .catch(() => setItems([]));
  }, [token]);
  useEffect(load, [load, refreshKey]);
  if (!items?.length) return null;
  const groups: { label: string; items: Sample[] }[] = [];
  for (const s of items) {
    const label = s.source_label ?? "from the ti&m starter kit";
    const g = groups.find((x) => x.label === label);
    if (g) g.items.push(s); else groups.push({ label, items: [s] });
  }
  return (
    <section className="samples" aria-label="Sample documents">
      {groups.map((g, gi) => (
      <div key={g.label}>
      {gi === 0 ? <h3>Sample documents <span className="muted small">· {g.label}</span></h3> : <h4 className="muted small">Sample documents · {g.label}</h4>}
      <ul>
        {g.items.map((s) => {
          const done = s.variants.filter((v) => s.added[v]);
          return (
            <li key={s.id}>
              <span className="grow brk">{s.title}</span>
              {done.length > 0 && <span className="badge ok"><Icon name="check" size={12} /> added</span>}
              {s.variants.map((v) => (
                <button key={v} className="ghost ic tip" data-tip={LABEL[v]} aria-label={`${LABEL[v]}: ${s.title}`}
                  disabled={busy || !!s.added[v]} onClick={() => onUse(s, v)}>
                  <Icon name={v === "pdf" ? "pdf" : "photo"} size={18} />
                </button>
              ))}
            </li>
          );
        })}
      </ul>
      </div>
      ))}
    </section>
  );
}
