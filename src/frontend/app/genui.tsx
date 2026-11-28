"use client";

/* eslint-disable @typescript-eslint/no-explicit-any */
import { useState, type ReactNode } from "react";
import { Icon, type Evidence } from "./components";
import { SwitchChart } from "./charts";
import { figText, type Figure, type PendingAction, type SpecNode } from "./lib";
import { Planner } from "./planner";
import { GoalCard } from "./goal";

export type GenCtx = {
  chartsOpen?: boolean;
  /** "chat": wide layout, charts and sliders live in the side panel. "side": render only charts and sliders. */
  slot?: "chat" | "side";
  chartOpen?: boolean;
  chartActive?: boolean;
  onChartToggle?: (open: boolean) => void;
  hideSliders?: boolean;
  figs: Map<string, Figure>;
  evidence: (ev: Evidence) => void;
  params: Record<string, number>;
  setParam: (name: string, value: number) => void;
  docTitle: (id: string) => string | undefined;
  askDoc: (id: string) => void;
  choose: (pattern: string, category: string, label: string) => void;
  token?: string;
  ask?: (text: string, opts?: { intent?: string; recipe_id?: string; context?: Record<string, string> }) => void;
  review?: (pa: PendingAction) => void;
};

const arr = (v: any): any[] => (Array.isArray(v) ? v : []);

export function figEv(f: Figure | undefined, ids: string[] | undefined, title: string): Evidence | null {
  const bookings = ids?.length ? ids : f?.source_booking_ids ?? [];
  const api = f?.source_api && f.source_api !== "bookings" ? f.source_api : null;
  if (!bookings.length && !f?.source_document && !api) return null;
  return { title: f?.label ?? title, valueText: f ? figText(f) : undefined, ids: bookings, document: f?.source_document, quote: f?.source_quote, api, parts: f?.parts };
}

function Val({ fig, ids, c, label }: { fig?: string; ids?: string[]; c: GenCtx; label?: string }) {
  const f = fig ? c.figs.get(fig) : undefined;
  if (!f) return <span className="muted" title="No figure attached">n/a</span>;
  const ev = figEv(f, ids, label ?? "");
  return ev
    ? <button className="chip" onClick={() => c.evidence(ev)}>{figText(f)}<sup>{f.id.replace("F", "")}</sup></button>
    : <b>{figText(f)}</b>;
}

function Label({ children }: { children: React.ReactNode }) {
  return <div className="g-label">{children}</div>;
}

function Tabs({ node, c }: { node: SpecNode; c: GenCtx }) {
  const tabs = arr(node.tabs);
  const [i, setI] = useState(0);
  if (!tabs.length) return null;
  return (
    <div className="g-tabs">
      <div role="tablist" className="seg">
        {tabs.map((t, k) => <button key={k} role="tab" aria-selected={k === i} className={k === i ? "on" : ""} onClick={() => setI(k)}>{String(t.label ?? `Tab ${k + 1}`)}</button>)}
      </div>
      <div className="g-stack">{arr(tabs[i]?.children).map((ch, k) => <Gen key={k} node={ch} c={c} />)}</div>
    </div>
  );
}

function Slider({ node, c }: { node: SpecNode; c: GenCtx }) {
  const name = String(node.param ?? "value");
  const min = Number(node.min ?? 0), max = Number(node.max ?? 100), step = Number(node.step ?? 1);
  const value = c.params[name] ?? Number(node.value ?? min);
  const id = `sl-${name}`;
  return (
    <div className="g-slider">
      <label htmlFor={id}><span>{String(node.label ?? name)}</span><b>{value.toLocaleString("de-CH")}</b></label>
      <input id={id} type="range" min={min} max={max} step={step} value={value}
        onChange={(e) => c.setParam(name, Number(e.target.value))} />
      <div className="muted small g-range"><span>{min.toLocaleString("de-CH")}</span><span>{max.toLocaleString("de-CH")}</span></div>
    </div>
  );
}

const TOPIC_COLORS = ["var(--c1)", "var(--c3)", "var(--c4)", "var(--c5)", "var(--c6)", "var(--c1-soft)"];
export const wrap = (t: string, n: number): string[] => {
  const out: string[] = [];
  let line = "";
  for (const w of t.split(/\s+/).filter(Boolean)) {
    if (line && (line + " " + w).length > n) { out.push(line); line = w; } else line = line ? line + " " + w : w;
  }
  if (line) out.push(line);
  return out.length ? out : [t];
};

function Flow({ node, c }: { node: SpecNode; c: GenCtx }) {
  const src = arr(node.sources).map((s) => ({ s, f: c.figs.get(s.fig) })).filter((x) => x.f && x.f.value > 0);
  const snk = arr(node.sinks).map((s) => ({ s, f: c.figs.get(s.fig) })).filter((x) => x.f && x.f.value > 0);
  if (!src.length || !snk.length) return <p className="muted small">No data.</p>;
  const total = snk.reduce((a, x) => a + x.f!.value, 0) || 1;
  const GAP = 3, H = 230, LX = 112, BW = 12, RX = 214, TX = RX + BW + 8, W = 360;
  const k = (H - GAP * (snk.length - 1)) / total;
  let ry = 0, ly = 0, topic = 0;
  const bars = snk.map((x) => {
    const h = Math.max(x.f!.value * k, 1.5);
    const color = x.s.tone === "goal" ? "var(--c2)" : TOPIC_COLORS[topic++ % TOPIC_COLORS.length];
    const b = { x, h, y: ry, ly, color };
    ry += h + GAP; ly += x.f!.value * k;
    return b;
  });
  const lbl: number[] = [];
  const names = bars.map((b) => wrap(String(b.x.s.label ?? ""), 22));
  bars.forEach((b, i) => { const want = b.y + b.h / 2; lbl.push(i ? Math.max(want, lbl[i - 1] + 11 * names[i - 1].length + 16) : Math.max(want, 11)); });
  const height = Math.max(H, lbl[lbl.length - 1] + 11 * names[names.length - 1].length + 16);
  let sy = 0;
  const srcBars = src.map((x) => { const h = x.f!.value * k; const b = { x, h, y: sy }; sy += h; return b; });
  const mid = (LX + BW + RX) / 2;
  const aria = `${node.title ?? "Money flow"}: ` + snk.map((x) => `${x.s.label} ${figText(x.f)}`).join(", ");
  const click = (x: { s: any; f: Figure | undefined }) => { const ev = figEv(x.f, x.s.booking_ids, String(x.s.label ?? "")); return ev ? () => c.evidence(ev) : undefined; };
  return (
    <div className="g-flow">
      {node.title && <Label>{String(node.title)}</Label>}
      <svg viewBox={`0 0 ${W} ${height}`} className="chart" role="img" aria-label={aria}>
        {bars.map((b, i) => {
          const y0 = b.ly, y1 = b.ly + b.x.f!.value * k;
          return <path key={`r${i}`} d={`M${LX + BW},${y0} C${mid},${y0} ${mid},${b.y} ${RX},${b.y} L${RX},${b.y + b.h} C${mid},${b.y + b.h} ${mid},${y1} ${LX + BW},${y1} Z`} fill={b.color} opacity="0.28" />;
        })}
        {srcBars.map((b, i) => {
          const gap = b.x.s.tone === "gap";
          const cy = b.y + b.h / 2, on = click(b.x);
          return (
            <g key={`s${i}`} onClick={on} className={on ? "hit" : undefined}>
              <rect x={LX} y={b.y} width={BW} height={Math.max(b.h, 1.5)} rx="2" fill={gap ? "var(--c6)" : "var(--c4)"} opacity={gap ? 0.55 : 1} />
              {(() => { const ls = wrap(String(b.x.s.label ?? ""), 16); return (<>
                <text x={LX - 6} y={cy - 1 - (ls.length - 1) * 5.5} fontSize="10.5" textAnchor="end" fill="var(--text)" fontWeight="600">{ls.map((l, j) => <tspan key={j} x={LX - 6} dy={j ? 11 : 0}>{l}</tspan>)}</text>
                <text x={LX - 6} y={cy + 11 + (ls.length - 1) * 5.5} fontSize="10" textAnchor="end" fill="var(--muted)">{figText(b.x.f)}</text>
              </>); })()}
            </g>
          );
        })}
        {bars.map((b, i) => {
          const on = click(b.x);
          return (
            <g key={`k${i}`} onClick={on} className={on ? "hit" : undefined}>
              <rect x={RX} y={b.y} width={BW} height={b.h} rx="2" fill={b.color} />
              <text x={TX} y={lbl[i] - 1} fontSize="10.5" fill="var(--text)" fontWeight="600">{names[i].map((l, j) => <tspan key={j} x={TX} dy={j ? 11 : 0}>{l}</tspan>)}</text>
              <text x={TX} y={lbl[i] - 1 + 11 * names[i].length} fontSize="10" fill="var(--muted)">{figText(b.x.f)}</text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

function Choice({ node, c }: { node: SpecNode; c: GenCtx }) {
  return (
    <div className="g-choice">
      <Label>{String(node.question ?? "")}</Label>
      {node.fig && <div className="small muted">In the period: <Val fig={node.fig} ids={node.booking_ids} c={c} label={String(node.pattern ?? "")} /></div>}
      <div className="g-chips" role="group" aria-label="Choose a topic">
        {arr(node.options).map((o, i) => <button key={i} className="ghost mini" onClick={() => c.choose(String(node.pattern ?? ""), String(o.category ?? ""), String(o.label ?? ""))}>{String(o.label ?? "")}</button>)}
      </div>
    </div>
  );
}

function ChartBox({ node, c, children }: { node: SpecNode; c: GenCtx; children: ReactNode }) {
  return (
    <details className="chartbox" open={c.chartOpen} onToggle={(e) => c.onChartToggle?.(e.currentTarget.open)}>
      <summary>Show chart{node.title ? `: ${String(node.title)}` : ""}</summary>
      <div>{children}</div>
    </details>
  );
}

function SideToggle({ node, c }: { node: SpecNode; c: GenCtx }) {
  return (
    <button type="button" className="ghost chartbtn" aria-pressed={!!c.chartActive} onClick={() => c.onChartToggle?.(!c.chartActive)}>
      {c.chartActive ? "Hide chart" : "Show chart"}{node.title ? `: ${String(node.title)}` : ""}
    </button>
  );
}

function gate(node: SpecNode, c: GenCtx, render: (c: GenCtx) => ReactNode): ReactNode {
  if (c.slot === "side" || c.chartsOpen) return render(c);
  if (c.slot === "chat") return <SideToggle node={node} c={c} />;
  return <ChartBox node={node} c={c}>{render({ ...c, chartsOpen: true })}</ChartBox>;
}

function hasVisual(node: SpecNode | null | undefined): boolean {
  if (!node || typeof node !== "object") return false;
  if (node.type === "slider" || node.type === "planner" || node.type === "goal") return true;
  return hasChart(node) || arr(node.children).some((ch) => hasVisual(ch)) || arr(node.tabs).some((t: any) => arr(t?.children).some((ch) => hasVisual(ch)));
}

export function hasChart(node: SpecNode | null | undefined): boolean {
  if (!node || typeof node !== "object") return false;
  if (node.type === "bar" || node.type === "line" || node.type === "donut" || node.type === "flow") return true;
  return arr(node.children).some((ch) => hasChart(ch)) || arr(node.tabs).some((t: any) => arr(t?.children).some((ch) => hasChart(ch)));
}

export function Gen({ node, c }: { node: SpecNode; c: GenCtx }) {
  if (!node || typeof node !== "object") return null;
  if (c.slot === "side" && !hasVisual(node)) return null;
  switch (node.type) {
    case "stack": {
      const kids = arr(node.children);
      const pl = kids.find((k) => k?.type === "planner");
      const shown = pl ? kids.filter((k) => !(k?.type === "bar" && k.title === pl.title)) : kids;
      return <div className="g-stack">{shown.map((ch, i) => <Gen key={i} node={ch} c={c} />)}</div>;
    }
    case "grid": {
      const cols = Math.min(Math.max(Number(node.columns ?? 2), 1), 4);
      return <div className="g-grid" style={{ ["--cols" as string]: cols }}>{arr(node.children).map((ch, i) => <Gen key={i} node={ch} c={c} />)}</div>;
    }
    case "tabs":
      return <Tabs node={node} c={c} />;
    case "kpi":
      return (
        <div className="g-kpi">
          <Label>{String(node.label ?? "")}</Label>
          <div className="kpi"><Val fig={node.fig} c={c} label={String(node.label ?? "")} /></div>
        </div>
      );
    case "bar":
    case "line":
    case "donut":
      if (c.slot !== "side" && !c.chartsOpen) return gate(node, c, (cc) => <Gen node={node} c={cc} />);
      return <div>{node.title && <Label>{String(node.title)}</Label>}<SwitchChart key={JSON.stringify(node)} node={node} c={c} /></div>;
    case "table": {
      const cols = arr(node.columns).map(String);
      const isNum = (cell: any) => (typeof cell === "object" && cell ? !!cell.fig : /^F\d+$/.test(String(cell)));
      const numCols = cols.filter((_, j) => arr(node.rows).some((r) => isNum(arr(r.cells ?? r)[j]))).length;
      return (
        <div className="tablewrap">
          <table className={numCols > 1 ? "multi" : undefined}>
            <thead><tr>{cols.map((h, i) => <th key={i}>{h}</th>)}<th aria-label="Receipts" /></tr></thead>
            <tbody>
              {arr(node.rows).map((r, i) => {
                const cells = arr(r.cells ?? r);
                const ids: string[] = arr(r.booking_ids);
                return (
                  <tr key={i}>
                    {cells.map((cell, j) => {
                      const ref = typeof cell === "object" && cell ? cell.fig : /^F\d+$/.test(String(cell)) ? String(cell) : null;
                      return (
                        <td key={j} className={ref ? "num" : j === 0 ? "lead" : undefined} data-label={cols[j] ?? ""}>
                          {ref ? <Val fig={ref} c={c} /> : typeof cell === "object" && cell ? String(cell.text ?? cell.label ?? "") : String(cell ?? "")}
                          {!ref && typeof cell === "object" && cell?.note && <span className="src-note">{String(cell.note)}</span>}
                        </td>
                      );
                    })}
                    <td className="num">
                      {ids.length > 0 && <button className="ghost mini" onClick={() => c.evidence({ title: String(typeof cells[0] === "object" && cells[0] ? cells[0].text ?? cells[0].label ?? "Row" : cells[0] ?? "Row"), ids })}>{ids.length} {ids.length === 1 ? "receipt" : "receipts"}</button>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      );
    }
    case "list":
      return (
        <ul className="g-list">
          {arr(node.items).map((it, i) => (
            <li key={i}>
              <span className="grow">{typeof it === "string" ? it : String(it.label ?? it.text ?? "")}</span>
              {typeof it === "object" && it?.fig && <Val fig={it.fig} ids={it.booking_ids} c={c} />}
            </li>
          ))}
        </ul>
      );
    case "timeline":
      return (
        <ol className="g-timeline">
          {arr(node.items).map((it, i) => (
            <li key={i}>
              <span className="g-date">{String(it.date ?? "")}</span>
              <span className="grow">{String(it.label ?? "")}</span>
              {it.fig && <Val fig={it.fig} ids={it.booking_ids} c={c} />}
            </li>
          ))}
        </ol>
      );
    case "progress": {
      const v = c.figs.get(node.fig_value), t = c.figs.get(node.fig_target);
      if (!t || !t.value) return <div className="g-progress"><Label>{String(node.label ?? "")}</Label><p className="muted small">No amount set yet &ndash; tell me the amount.</p></div>;
      if (!v || !v.value) return <div className="g-progress"><Label>{String(node.label ?? "")}</Label><p className="muted small">Not started yet &ndash; goal <Val fig={node.fig_target} c={c} /></p></div>;
      const pct = v && t && t.value ? Math.max(0, Math.min(100, (v.value / t.value) * 100)) : 0;
      return (
        <div className="g-progress">
          <div className="row"><Label>{String(node.label ?? "")}</Label></div>
          <div className="bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(pct)}><i style={{ width: `${pct}%` }} /></div>
          <div className="row between small"><Val fig={node.fig_value} c={c} /><span className="muted">of</span><Val fig={node.fig_target} c={c} /></div>
        </div>
      );
    }
    case "compare":
      return (
        <div className="g-compare">
          {node.label && <Label>{String(node.label)}</Label>}
          <div className="g-cmp">
            <div><span className="muted small">Before</span><div className="kpi sm"><Val fig={node.before_fig} c={c} /></div></div>
            <span className="g-arrow" aria-hidden="true"><Icon name="chev" /></span>
            <div><span className="muted small">After</span><div className="kpi sm"><Val fig={node.after_fig} c={c} /></div></div>
          </div>
        </div>
      );
    case "checklist":
      return (
        <ul className="g-check">
          {arr(node.items).map((it, i) => {
            const ids: string[] = arr(it.booking_ids);
            return (
              <li key={i} className={it.ok ? "ok" : "no"}>
                <span className="mark" role="img" aria-label={it.ok ? "Yes" : "No"}><Icon name={it.ok ? "check" : "cross"} size={16} /></span>
                <span className="grow">{String(it.label ?? "")}</span>
                {it.fig && <Val fig={it.fig} ids={ids} c={c} />}
                {!it.fig && ids.length > 0 && <button className="ghost mini" onClick={() => c.evidence({ title: String(it.label ?? ""), ids })}>{ids.length} {ids.length === 1 ? "receipt" : "receipts"}</button>}
              </li>
            );
          })}
        </ul>
      );
    case "flow":
      if (c.slot !== "side" && !c.chartsOpen) return gate(node, c, (cc) => <Gen node={node} c={cc} />);
      return (
        <SwitchChart
          key={JSON.stringify(node)}
          node={{ type: "bar", title: node.title, series: arr(node.sinks).map((s) => ({ label: s.label, fig: s.fig, booking_ids: s.booking_ids })) }}
          c={c}
          flow={<Flow node={node} c={c} />}
        />
      );
    case "choice":
      return <Choice node={node} c={c} />;
    case "planner":
      return <Planner node={node} c={c} />;
    case "goal":
      return <GoalCard node={node} c={c} />;
    case "slider":
      return c.hideSliders && c.slot !== "side" ? null : <Slider node={node} c={c} />;
    case "callout":
      if (node.tone === "quiet") {
        return (
          <p className="g-quiet muted small">
            {String(node.text ?? "")}{" "}
            {arr(node.items).map((it, i) => <span key={i}>{i > 0 && " · "}{it.label ? `${it.label} ` : ""}<Val fig={it.fig} ids={it.booking_ids} c={c} label={String(it.label ?? node.text ?? "")} /></span>)}
          </p>
        );
      }
      return <div className={`g-callout ${["warn", "ok"].includes(node.tone) ? node.tone : "info"}`}><Icon name={node.tone === "ok" ? "check" : node.tone === "warn" ? "warn" : "spark"} size={16} /><span>{String(node.text ?? "")}</span></div>;
    case "doc_card": {
      const id = String(node.doc_id ?? "");
      return (
        <div className="g-doc">
          <span className="grow brk">{c.docTitle(id) ?? "Document"}</span>
          {node.open ? (
            <button className="ghost mini" onClick={() => window.dispatchEvent(new CustomEvent("trustroom:open-doc", { detail: id }))}>Open the letter</button>
          ) : (
            <button className="ghost mini" onClick={() => c.askDoc(id)}>Ask about it</button>
          )}
        </div>
      );
    }
    default:
      return null;
  }
}

export function collectSliders(node: SpecNode | null | undefined, out: Record<string, number> = {}): Record<string, number> {
  if (!node || typeof node !== "object") return out;
  if (node.type === "slider" && node.param) out[String(node.param)] = Number(node.value ?? node.min ?? 0);
  for (const ch of arr(node.children)) collectSliders(ch, out);
  for (const t of arr(node.tabs)) for (const ch of arr(t.children)) collectSliders(ch, out);
  return out;
}
