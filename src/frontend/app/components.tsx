"use client";

import { HowSteps } from "./howsteps";
import { useEffect, useState } from "react";
import { plainStep, plainTool } from "./howsteps";
import { api, cleanText, fmt, inFrame, movementsPath, navigateEbanking, type AgentReply, type Booking, type Guardrail, type WidgetSpec } from "./lib";

export type IconName = "check" | "cross" | "warn" | "lock" | "user" | "chev" | "up" | "down" | "camera" | "clip" | "plus" | "spark" | "gear" | "eye" | "flag" | "send" | "back" | "build" | "pdf" | "photo";

export function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  const p = { width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true, className: "icon" };
  switch (name) {
    case "check": return <svg {...p}><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>;
    case "cross": return <svg {...p}><path d="M6 6l12 12M18 6L6 18" /></svg>;
    case "warn": return <svg {...p}><path d="M12 4l9 16H3z" /><path d="M12 10v4M12 17.5v.01" /></svg>;
    case "lock": return <svg {...p}><rect x="5" y="11" width="14" height="9" rx="2" /><path d="M8 11V8a4 4 0 018 0v3" /></svg>;
    case "user": return <svg {...p}><circle cx="12" cy="8" r="4" /><path d="M4 21c1-4 4-6 8-6s7 2 8 6" /></svg>;
    case "chev": return <svg {...p}><path d="M9 6l6 6-6 6" /></svg>;
    case "up": return <svg {...p}><path d="M6 15l6-6 6 6" /></svg>;
    case "down": return <svg {...p}><path d="M6 9l6 6 6-6" /></svg>;
    case "camera": return <svg {...p}><path d="M4 8h3l2-3h6l2 3h3v11H4z" /><circle cx="12" cy="13" r="3.5" /></svg>;
    case "clip": return <svg {...p}><path d="M20 11.5l-8 8a5 5 0 01-7-7l8.5-8.5a3.3 3.3 0 014.7 4.7L9.7 17.2a1.7 1.7 0 01-2.4-2.4l7.5-7.5" /></svg>;
    case "plus": return <svg {...p}><path d="M12 5v14M5 12h14" /></svg>;
    case "gear": return <svg {...p}><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z" /></svg>;
    case "send": return <svg {...p}><path d="M4 12h15M13 6l6 6-6 6" /></svg>;
    case "eye": return <svg {...p}><path d="M1.5 12S5.5 5 12 5s10.5 7 10.5 7-4 7-10.5 7S1.5 12 1.5 12z" /><circle cx="12" cy="12" r="3" /></svg>;
    case "flag": return <svg {...p}><path d="M5 21V4" /><path d="M5 4h12l-2.2 4L17 12H5" /></svg>;
    case "back": return <svg {...p}><path d="M15 6l-6 6 6 6" /></svg>;
    case "build": return <svg {...p}><rect x="4" y="4" width="7" height="7" rx="1.5" /><rect x="13" y="4" width="7" height="7" rx="1.5" /><rect x="8.5" y="13" width="7" height="7" rx="1.5" /></svg>;
    case "pdf": return <svg {...p}><path d="M7 3h7l4 4v14H7z" /><path d="M14 3v4h4M10 13h5M10 17h5" /></svg>;
    case "photo": return <svg {...p}><rect x="4" y="5" width="16" height="14" rx="2" /><circle cx="9" cy="10" r="1.5" /><path d="M5 18l5-5 3 3 2-2 4 4" /></svg>;
    case "spark": return <svg {...p}><path d="M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2z" /></svg>;
  }
}

export type Point = { label: string; value: number; text: string; onClick?: () => void };

const isPeriod = (l: string) => /^\d{4}-\d{2}(-\d{2})?$/.test(l) || /^[A-Z][a-z]{2}( \d{4})?$/.test(l);

export function HBars({ title, points }: { title: string; points: Point[] }) {
  const max = Math.max(1, ...points.map((p) => Math.abs(p.value)));
  const hi = points.reduce((a, p, i) => (p.value > (points[a]?.value ?? -Infinity) ? i : a), 0);
  return (
    <ul className="hbars" aria-label={title}>
      {points.map((p, i) => (
        <li key={i} title={`${p.label}: ${p.text}`}>
          <span className="hb-label">{p.label}</span>
          <span className="hb-track"><i className={i === hi ? "hi" : ""} style={{ width: `${Math.max(1.5, (Math.abs(p.value) / max) * 100)}%` }} /></span>
          {p.onClick ? <button type="button" className="chip" onClick={p.onClick}>{p.text}</button> : <b>{p.text}</b>}
        </li>
      ))}
    </ul>
  );
}

export function BarSvg({ title, points }: { title: string; points: Point[] }) {
  if (points.some((p) => !isPeriod(p.label) && p.label.length > 6)) return <HBars title={title} points={points} />;
  const n = Math.max(points.length, 1);
  const W = 320, H = 190, L = 6, B = 26, T = 18;
  const max = Math.max(1, ...points.map((p) => p.value));
  const min = Math.min(0, ...points.map((p) => p.value));
  const y = (v: number) => T + (H - T - B) * (1 - (v - min) / (max - min || 1));
  const step = (W - L * 2) / n;
  const bw = Math.min(step * 0.7, 34);
  const hi = points.reduce((a, p, i) => (p.value > (points[a]?.value ?? -Infinity) ? i : a), 0);
  const showAll = n <= 4;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label={`${title}: ${points.map((p) => `${p.label} ${p.text}`).join(", ")}`}>
      <line x1={L} x2={W - L} y1={y(0)} y2={y(0)} stroke="var(--line)" />
      {points.map((p, i) => {
        const cx = L + i * step + step / 2;
        return (
          <g key={i} onClick={p.onClick} className={p.onClick ? "hit" : undefined}>
            <rect x={cx - bw / 2} y={Math.min(y(p.value), y(0))} width={bw} height={Math.max(1, Math.abs(y(p.value) - y(0)))} fill={i === hi ? "var(--c1)" : "var(--c1-soft)"} rx="2" />
            {(showAll || i === hi) && <text x={cx} y={Math.min(y(p.value), y(0)) - 4} fontSize="9.5" textAnchor="middle" fill="var(--text)" fontWeight="600">{p.text}</text>}
            {(n <= 8 || i % Math.ceil(n / 8) === 0) && <text x={cx} y={H - 9} fontSize="10" textAnchor="middle" fill="var(--muted)">{isPeriod(p.label) && p.label.length > 7 ? p.label.slice(-5) : p.label}</text>}
          </g>
        );
      })}
    </svg>
  );
}

export type GroupBar = { label: string; value: number; text: string; onClick?: () => void };
export type BarGroup = { label: string; bars: GroupBar[] };

export function GroupedBarSvg({ title, groups, legend }: { title: string; groups: BarGroup[]; legend: string[] }) {
  if (groups.some((g) => g.label.length > 4)) {
    const max = Math.max(1, ...groups.flatMap((g) => g.bars.map((b) => Math.abs(b.value))));
    return (
      <div className="gbar">
        <ul className="hbars grouped" aria-label={title} style={{ ["--hb-year" as string]: `${Math.max(2.6, Math.max(0, ...legend.map((l) => (l ?? "").length)) * 0.5)}rem` }}>
          {groups.map((g, gi) => (
            <li key={gi}>
              <span className="hb-label">{g.label}</span>
              {g.bars.map((b, bi) => (
                <span className="hb-row" key={bi} title={`${g.label} ${legend[bi] ?? ""}: ${b.text}`}>
                  <span className="hb-year muted small">{legend[bi] ?? ""}</span>
                  <span className="hb-track"><i className={bi === g.bars.length - 1 ? "now" : "prev"} style={{ width: `${Math.max(1.5, (Math.abs(b.value) / max) * 100)}%` }} /></span>
                  {b.onClick ? <button type="button" className="chip" onClick={b.onClick}>{b.text}</button> : <b>{b.text}</b>}
                </span>
              ))}
            </li>
          ))}
        </ul>
        <div className="glegend small muted" aria-hidden="true">{legend.map((l, i) => <span key={i}><i className={i === legend.length - 1 ? "now" : ""} />{l}</span>)}</div>
      </div>
    );
  }
  const n = Math.max(groups.length, 1);
  const W = 320, H = 200, L = 6, B = 30, T = 18;
  const all = groups.flatMap((g) => g.bars.map((b) => b.value));
  const max = Math.max(1, ...all);
  const y = (v: number) => T + (H - T - B) * (1 - v / max);
  const step = (W - L * 2) / n;
  const bw = Math.min((step * 0.8) / 2, 16);
  const showVals = n <= 3;
  const clip = (t: string, k: number) => (t.length > k ? t.slice(0, k - 1) + "…" : t);
  return (
    <div className="gbar">
      <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label={`${title}: ${groups.map((g) => `${g.label} ${g.bars.map((b, i) => `${legend[i] ?? ""} ${b.text}`).join(", ")}`).join("; ")}`}>
        <line x1={L} x2={W - L} y1={y(0)} y2={y(0)} stroke="var(--line)" />
        {groups.map((g, gi) => {
          const cx = L + gi * step + step / 2;
          return (
            <g key={gi}>
              {g.bars.map((b, bi) => {
                const x = cx - bw + bi * bw;
                return (
                  <g key={bi} onClick={b.onClick} className={b.onClick ? "hit" : undefined}>
                    <title>{`${g.label} ${legend[bi] ?? ""}: ${b.text}`}</title>
                    <rect x={x} y={y(Math.max(b.value, 0))} width={bw - 1} height={Math.max(1, y(0) - y(Math.max(b.value, 0)))} fill={bi === g.bars.length - 1 ? "var(--c1)" : "var(--c1-soft)"} rx="2" />
                    {showVals && <text x={x + bw / 2} y={y(Math.max(b.value, 0)) - 4} fontSize="8.5" textAnchor="middle" fill="var(--text)" fontWeight="600">{b.text.replace("CHF ", "")}</text>}
                  </g>
                );
              })}
              <text x={cx} y={H - 12} fontSize={n > 8 ? 8.5 : 9.5} textAnchor="middle" fill="var(--muted)">{clip(g.label, n > 8 ? 4 : 8)}</text>
            </g>
          );
        })}
      </svg>
      <div className="glegend small muted" aria-hidden="true">{legend.map((l, i) => <span key={i}><i className={i === legend.length - 1 ? "now" : ""} />{l}</span>)}</div>
    </div>
  );
}

export function LegacyChart({ spec }: { spec: WidgetSpec }) {
  if (spec.type === "kpi") {
    const v = spec.series?.[0]?.values?.[0];
    return <div className="kpi">{v === undefined ? "-" : fmt(v, "CHF")}</div>;
  }
  if (spec.type === "table") {
    return (
      <div className="tablewrap">
        <table>
          <thead><tr>{(spec.columns ?? []).map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>
            {(spec.rows ?? []).map((r, i) => (
              <tr key={i}>{r.map((c, j) => <td key={j}>{typeof c === "number" ? fmt(c) : c}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  const labels = spec.labels ?? [];
  const items = (spec.series ?? [])[0]?.values ?? [];
  return <BarSvg title={spec.title} points={items.map((v, i) => ({ label: labels[i] ?? "", value: v, text: fmt(v, "CHF") }))} />;
}

export type Evidence = { title: string; valueText?: string; ids: string[]; document?: string | null; quote?: string | null; api?: string | null; parts?: { label: string; value: number; source?: string; op?: "plus" }[] };

const API_NAMES: Record<string, string> = {
  "upcoming-payments": "your upcoming payments",
  "standing-orders": "your standing orders",
  "loan-transactions": "your loan transactions",
  loans: "your loans",
  accounts: "your accounts",
  memory: "what you told me",
  "your request": "your request",
  "balance-preview": "the bank's balance preview",
};

export function EvidenceSheet({ ev, token, onClose }: { ev: Evidence; token: string; onClose: () => void }) {
  const [rows, setRows] = useState<Booking[] | null>(null);
  const [sum, setSum] = useState<number | null>(null);
  const [err, setErr] = useState("");
  const key = ev.ids.join(",");
  useEffect(() => {
    if (!ev.ids.length) { setRows([]); return; }
    setRows(null);
    api<{ items: Booking[]; sum?: number }>(`/api/bookings?ids=${encodeURIComponent(key)}`, token)
      .then((d) => { setRows(d.items); setSum(d.sum ?? d.items.reduce((a, b) => a + b.amount, 0)); })
      .catch((e) => setErr(String(e.message ?? e)));
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  const path = movementsPath(ev.ids);
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <aside className="sheet" role="dialog" aria-label="Evidence">
        <div className="sheet-head">
          <div>
            <div className="muted small">{ev.title}</div>
            {ev.valueText && <strong className="big">{ev.valueText}</strong>}
          </div>
          <button className="ghost" onClick={onClose} aria-label="Close">Close</button>
        </div>
        {path && inFrame() && <button className="ghost" onClick={() => navigateEbanking(path)}>Open in e-banking</button>}
        {ev.document && <p className="small">Source document: <b className="brk">{cleanText(ev.document)}</b></p>}
        {ev.quote && <p className="small">Found in the document: <q className="brk">{cleanText(ev.quote)}</q></p>}
        {!!ev.parts?.length && (
          <div className="tablewrap">
            <p className="small">How this number is built:</p>
            <table>
              <tbody>
                {ev.parts.map((p, i) => (
                  <tr key={i}>
                    <td>{i === 0 ? p.label : `${p.op === "plus" ? "plus" : "minus"} ${p.label}`}{p.source && <div className="muted small">Source: {API_NAMES[p.source] ?? p.source}</div>}</td>
                    <td className="num">{fmt(i === 0 ? p.value : Math.abs(p.value))}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot><tr><td>= {ev.title}</td><td className="num">{ev.valueText}</td></tr></tfoot>
            </table>
          </div>
        )}
        {ev.api && !ev.parts?.length && <p className="small">Source: <b>{API_NAMES[ev.api] ?? ev.api}</b></p>}
        {err && <p className="warn">{err}</p>}
        {rows === null && !err && <p className="muted">Loading bookings...</p>}
        {rows && rows.length === 0 && !ev.document && !ev.api && !ev.parts?.length && <p className="muted">No bookings attached.</p>}
        {rows && rows.length > 0 && (
          <div className="tablewrap">
            <table>
              <thead><tr><th>Date</th><th>Text</th><th className="num">CHF</th></tr></thead>
              <tbody>
                {rows.map((b) => (
                  <tr key={b.booking_id}>
                    <td>{b.booking_date}</td>
                    <td>{b.counterparty_name || b.booking_text}{b.counterparty_name && b.booking_text && b.booking_text !== b.counterparty_name && <div className="muted small brk">{b.booking_text}</div>}</td>
                    <td className="num">{fmt(b.amount)}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot><tr><td colSpan={2}>Sum ({rows.length} bookings)</td><td className="num">{fmt(sum ?? 0)}</td></tr></tfoot>
            </table>
          </div>
        )}
      </aside>
    </>
  );
}

/** Guardrail layers as in the ti&m reference architecture. */
export const LAYERS: { id: string; label: string; what: string }[] = [
  { id: "input", label: "Input guardrailing", what: "Intent, jailbreak and personal data" },
  { id: "policy_tooling", label: "Policy & tooling", what: "Which tools and data this request may use" },
  { id: "retrieval_data", label: "Retrieval & data", what: "Only the customer's own data" },
  { id: "output", label: "Output guardrailing", what: "Compliance, numbers and unsafe content" },
  { id: "human_in_the_loop", label: "Human in the loop", what: "Nothing happens before you confirm" },
];

export function usedLine(reply: AgentReply): string {
  const t = reply.trust;
  const used: string[] = [];
  const nb = t.booking_ids.length;
  if (nb) used.push(`${nb} ${nb === 1 ? "booking" : "bookings"}`);
  const nd = t.documents.length;
  if (nd) used.push(nd === 1 ? `your document ${cleanText(t.documents[0])}` : `${nd} of your documents`);
  if (t.memory?.length) used.push("what you asked me to remember");
  return used.length ? `Used: your private account, ${used.join(", ")}.` : "Used: nothing from your accounts.";
}

export function Receipt({ reply }: { reply: AgentReply }) {
  const t = reply.trust;
  const fired = reply.guardrails.some((g) => g.triggered && g.id !== "action_confirmation_required" && g.id !== "debt_counselling_hint");
  const layered = reply.guardrails.some((g) => g.layer);
  const by = (id: string): Guardrail[] => reply.guardrails.filter((g) => g.layer === id);
  const other = reply.guardrails.filter((g) => !g.layer || !LAYERS.some((l) => l.id === g.layer));
  const usedAi = !!t.model && (t.steps.length === 0 || t.steps.some((s) => s.by === "apertus"));
  return (
    <div className="receipt">
      {!!reply.unverified.length && <p className="warn small">Numbers without evidence, treat with care: {reply.unverified.join(", ")}</p>}
    <details className="rdetails">
      <summary className="rsum" aria-label="Checked – show how this answer was checked"><Icon name="check" size={14} /><span>Checked</span>{fired && <span className="rsafe muted"> · safety rule applied</span>}</summary>
      <HowSteps reply={reply} />
      <dl className="rfacts">
        <dt>Runs on</dt><dd>the bank&rsquo;s servers in Switzerland</dd>
        {usedAi && <><dt>Training data</dt><dd>openly documented, opt-outs respected</dd></>}
      </dl>
      <p className="rline muted">{usedLine(reply)}</p>
      <dl>
        <dt>Model version</dt><dd>{t.model ?? "n/a"}</dd>
        <dt>Tools</dt><dd>{t.tools.length ? t.tools.map((x, i) => <span key={i} className="tool" title={x}>{plainTool(x)}</span>) : "none"}</dd>
        <dt>Data</dt>
        <dd>
          {t.booking_ids.length ? `${t.booking_ids.length} bookings` : "no bookings"}
          {t.documents.length ? `, documents: ${t.documents.map(cleanText).join(", ")}` : ""}
        </dd>
        {!!t.memory?.length && (<><dt>Used memory</dt><dd>{t.memory.map((m) => <span key={m.id} className="memchip">{m.text}{m.via === "calculation" ? " (as a parameter)" : ""}</span>)}</dd></>)}
      </dl>
      {t.steps.length > 0 && (
        <details className="rsteps">
          <summary className="small muted">Details: how this answer was made{t.routing === "fallback" ? " (fallback routing)" : ""}</summary>
          <ol className="small">
            {t.steps.map((st, i) => <li key={i}><span className="muted">{st.by === "apertus" ? "Apertus" : "Code"}:</span> {plainStep(cleanText(st.what))}</li>)}
          </ol>
        </details>
      )}
      <ol className="layers" aria-label="Guardrail layers">
        {LAYERS.map((l) => {
          const items = by(l.id);
          const hit = items.some((g) => g.triggered);
          const confirm = l.id === "human_in_the_loop";
          return (
            <li key={l.id} className={hit && !confirm ? "fired" : layered ? "pass" : "idle"}>
              <span className="lname">
                {layered && <Icon name={hit && !confirm ? "warn" : "check"} size={15} />}
                {confirm && hit ? "You confirm" : l.label}
              </span>
              <span className="muted small">{items.length ? items.map((g) => g.label + (g.triggered && !confirm ? " (acted)" : "")).join("; ") : l.what}</span>
            </li>
          );
        })}
      </ol>
      {other.length > 0 && (
        <div>{other.map((g) => <span key={g.id} className={`chip-g ${g.triggered ? "fired" : ""}`}>{g.label}{g.triggered ? " (acted)" : ""}</span>)}</div>
      )}
    </details>
    </div>
  );
}
