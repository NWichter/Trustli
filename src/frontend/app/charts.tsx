"use client";

/* eslint-disable @typescript-eslint/no-explicit-any */
import { useEffect, useId, useState, type ReactNode } from "react";
import { BarSvg, GroupedBarSvg } from "./components";
import { figEv, wrap, type GenCtx } from "./genui";
import { fmt, figText, type SpecNode } from "./lib";

type Pt = { label: string; value: number; text: string; scenario?: boolean; onClick?: () => void };
type Grp = { label: string; bars: (Pt | null)[] };
type Kind = "flow" | "bar" | "stacked" | "line" | "donut";

const COLORS = ["var(--c1)", "var(--c2)", "var(--c3)", "var(--c4)", "var(--c5)", "var(--c6)"];
const KIND_LABEL: Record<Kind, string> = { flow: "Flow", bar: "Bar", stacked: "Stacked", line: "Line", donut: "Donut" };
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const TIME_LABEL = /^(\d{4}-\d{2}(-\d{2})?|(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?( \d{2,4})?)$/i;
const isTime = (labels: string[]) => labels.length > 0 && labels.every((l) => TIME_LABEL.test(l.trim()));

const arr = (v: any): any[] => (Array.isArray(v) ? v : []);

function mk(c: GenCtx, s: any, title: string): Pt | null {
  const f = c.figs.get(s?.fig);
  if (!f) return null;
  const ev = figEv(f, s.booking_ids, title);
  return { label: String(s.label ?? f.label), value: f.value, text: figText(f), scenario: !!s.scenario, onClick: ev ? () => c.evidence(ev) : undefined };
}

function shortLabels(labels: string[]): string[][] {
  const m = labels.map((l) => /^(\d{4})-(\d{2})(-\d{2})?$/.exec(l));
  if (m.every(Boolean)) {
    const multi = new Set(m.map((x) => x![1])).size > 1;
    return m.map((x) => [`${MONTHS[+x![2] - 1] ?? x![2]}${multi ? ` ${x![1].slice(2)}` : ""}`]);
  }
  return labels.map((l) => {
    const w = wrap(l, 9).map((s) => (s.length > 10 ? s.slice(0, 9) + "…" : s));
    return w.length > 2 ? [w[0], w[1].slice(0, 8) + "…"] : w;
  });
}

function Hatch({ id }: { id: string }) {
  return (
    <defs>
      <pattern id={id} patternUnits="userSpaceOnUse" width="6" height="6" patternTransform="rotate(45)">
        <line x1="0" y1="0" x2="0" y2="6" stroke="var(--c2)" strokeWidth="2.4" />
      </pattern>
    </defs>
  );
}

const XLabels = ({ labels, x, y, every }: { labels: string[]; x: (i: number) => number; y: number; every: number }) => {
  const lines = shortLabels(labels);
  return (
    <>
      {lines.map((ls, i) => i % every === 0 && (
        <text key={i} x={x(i)} y={y} fontSize="9" textAnchor="middle" fill="var(--muted)">
          <title>{labels[i]}</title>
          {ls.map((l, j) => <tspan key={j} x={x(i)} dy={j ? 10 : 0}>{l}</tspan>)}
        </text>
      ))}
    </>
  );
};

function Legend({ names, colors }: { names: string[]; colors: string[] }) {
  return <div className="glegend small muted cs-legend">{names.map((l, i) => <span key={i}><i style={{ background: colors[i] }} />{l}</span>)}</div>;
}

function LineSvg({ title, labels, series, uid }: { title: string; labels: string[]; series: { color: string; pts: (Pt | null)[] }[]; uid: string }) {
  const n = labels.length;
  const all = series.flatMap((s) => s.pts.flatMap((p) => (p ? [p.value] : [])));
  if (!all.length) return <p className="muted small">No data.</p>;
  const W = 320, H = 190, L = 12, B = 40, T = 20;
  const max = Math.max(...all), min = Math.min(0, ...all);
  const y = (v: number) => T + (H - T - B) * (1 - (v - min) / (max - min || 1));
  const step = (W - L * 2) / Math.max(n, 1);
  const x = (i: number) => L + i * step + step / 2;
  const single = series.length === 1;
  const hi = single ? all.indexOf(max) : -1;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label={`${title}: ${series.flatMap((s) => s.pts.flatMap((p, i) => (p ? [`${labels[i]} ${p.text}`] : []))).join(", ")}`}>
      <Hatch id={`h${uid}`} />
      <line x1={L} x2={W - L} y1={y(0)} y2={y(0)} stroke="var(--line)" />
      {series.map((s, si) => (
        <g key={si}>
          {s.pts.slice(0, -1).map((p, i) => {
            const q = s.pts[i + 1];
            if (!p || !q) return null;
            return <line key={i} x1={x(i)} y1={y(p.value)} x2={x(i + 1)} y2={y(q.value)} stroke={s.color} strokeWidth="2.2" strokeLinecap="round" strokeDasharray={p.scenario || q.scenario ? "5 4" : undefined} />;
          })}
          {s.pts.map((p, i) => p && (
            <g key={i} onClick={p.onClick} className={p.onClick ? "hit" : undefined}>
              <title>{`${labels[i]}: ${p.text}${p.scenario ? " (your assumption)" : ""}`}</title>
              <circle cx={x(i)} cy={y(p.value)} r="11" fill="transparent" />
              <circle cx={x(i)} cy={y(p.value)} r={single && i === hi ? 4.5 : 3.5} fill={p.scenario ? "var(--card)" : s.color} stroke={s.color} strokeWidth="2" />
              {single && (i === hi || n <= 4) && <text x={x(i)} y={y(p.value) - 8} fontSize="9.5" textAnchor="middle" fill="var(--text)" fontWeight="600">{p.text}</text>}
            </g>
          ))}
        </g>
      ))}
      <XLabels labels={labels} x={x} y={H - B + 14} every={n <= 12 ? 1 : Math.ceil(n / 8)} />
    </svg>
  );
}

function StackedSvg({ title, groups, legend, uid }: { title: string; groups: Grp[]; legend: string[]; uid: string }) {
  const n = groups.length;
  const W = 320, H = 200, L = 6, B = 40, T = 18;
  const sums = groups.map((g) => g.bars.reduce((a, b) => a + Math.max(b?.value ?? 0, 0), 0));
  const max = Math.max(1, ...sums);
  const y = (v: number) => T + (H - T - B) * (1 - v / max);
  const step = (W - L * 2) / Math.max(n, 1);
  const bw = Math.min(step * 0.7, 36);
  const x = (i: number) => L + i * step + step / 2;
  return (
    <div className="gbar">
      <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label={`${title}: ${groups.map((g) => `${g.label} ${g.bars.map((b, i) => (b ? `${legend[i] ?? ""} ${b.text}` : "")).filter(Boolean).join(", ")}`).join("; ")}`}>
        <Hatch id={`h${uid}`} />
        <line x1={L} x2={W - L} y1={y(0)} y2={y(0)} stroke="var(--line)" />
        {groups.map((g, gi) => {
          let acc = 0;
          return (
            <g key={gi}>
              {g.bars.map((b, bi) => {
                if (!b || b.value <= 0) return null;
                const y0 = y(acc), y1 = y(acc + b.value);
                acc += b.value;
                const p = { x: x(gi) - bw / 2, y: y1, width: bw, height: Math.max(1, y0 - y1) };
                return (
                  <g key={bi} onClick={b.onClick} className={b.onClick ? "hit" : undefined}>
                    <title>{`${g.label} ${legend[bi] ?? b.label}: ${b.text}${b.scenario ? " (your assumption)" : ""}`}</title>
                    <rect {...p} fill={COLORS[bi % 6]} fillOpacity={b.scenario ? 0.35 : 1} stroke="var(--card)" strokeWidth="0.6" />
                    {b.scenario && <rect {...p} fill={`url(#h${uid})`} stroke="var(--c2)" strokeDasharray="3 2" />}
                  </g>
                );
              })}
              {n <= 6 && <text x={x(gi)} y={y(sums[gi]) - 4} fontSize="9" textAnchor="middle" fill="var(--text)" fontWeight="600">{Math.round(sums[gi]).toLocaleString("de-CH")}</text>}
            </g>
          );
        })}
        <XLabels labels={groups.map((g) => g.label)} x={x} y={H - B + 14} every={n <= 12 ? 1 : Math.ceil(n / 8)} />
      </svg>
      <Legend names={legend} colors={legend.map((_, i) => COLORS[i % 6])} />
    </div>
  );
}

function DonutSvg({ title, pts, uid }: { title: string; pts: Pt[]; uid: string }) {
  const total = pts.reduce((a, p) => a + Math.abs(p.value), 0) || 1;
  const R = 40, C = 2 * Math.PI * R;
  let off = 0;
  return (
    <div className="g-donut">
      <svg viewBox="0 0 100 100" role="img" aria-label={`${title}: ${pts.map((p) => `${p.label} ${p.text}`).join(", ")}`} className="donut">
        <Hatch id={`h${uid}`} />
        <g transform="rotate(-90 50 50)">
          {pts.map((p, i) => {
            const len = (Math.abs(p.value) / total) * C;
            const d = `${Math.max(len - 0.8, 0.1)} ${C}`;
            const o = -off;
            off += len;
            return (
              <g key={i} onClick={p.onClick} className={p.onClick ? "hit" : undefined}>
                <title>{`${p.label}: ${p.text}${p.scenario ? " (your assumption)" : ""}`}</title>
                <circle cx="50" cy="50" r={R} fill="none" stroke={COLORS[i % 6]} strokeOpacity={p.scenario ? 0.35 : 1} strokeWidth="16" strokeDasharray={d} strokeDashoffset={o} />
                {p.scenario && <circle cx="50" cy="50" r={R} fill="none" stroke={`url(#h${uid})`} strokeWidth="16" strokeDasharray={d} strokeDashoffset={o} />}
              </g>
            );
          })}
        </g>
      </svg>
      <ul className="g-legend">
        {pts.map((p, i) => (
          <li key={i}>
            <i style={{ background: COLORS[i % 6] }} />
            <span className="grow">{p.label}{p.scenario && <span className="muted small"> (your assumption)</span>}</span>
            {p.onClick ? <button type="button" className="chip" onClick={p.onClick}>{p.text}</button> : <b>{p.text}</b>}
          </li>
        ))}
      </ul>
    </div>
  );
}

const Val = ({ p }: { p: Pt }) => (p.onClick ? <button type="button" className="chip" onClick={p.onClick}>{p.text}</button> : <b>{p.text}</b>);

function HList({ title, groups, legend }: { title: string; groups: Grp[]; legend: string[] }) {
  const flat = groups.every((g) => g.bars.length === 1) && !legend.length;
  const max = Math.max(1, ...groups.flatMap((g) => g.bars.map((b) => Math.abs(b?.value ?? 0))));
  const bar = (b: Pt, cls: string) => <i className={`${cls}${b.scenario ? " sc" : ""}`} style={{ width: `${Math.max(1.5, (Math.abs(b.value) / max) * 100)}%` }} />;
  const hi = flat ? groups.reduce((a, g, i) => ((g.bars[0]?.value ?? -Infinity) > (groups[a].bars[0]?.value ?? -Infinity) ? i : a), 0) : -1;
  return (
    <div className="gbar">
      <ul className={`hbars${flat ? "" : " grouped"}`} aria-label={title}>
        {groups.map((g, gi) => flat ? (
          <li key={gi} title={`${g.label}: ${g.bars[0]?.text}${g.bars[0]?.scenario ? " (your assumption)" : ""}`}>
            <span className="hb-label">{g.label}</span>
            <span className="hb-track">{g.bars[0] && bar(g.bars[0], gi === hi ? "hi" : "")}</span>
            {g.bars[0] && <Val p={g.bars[0]} />}
          </li>
        ) : (
          <li key={gi}>
            <span className="hb-label">{g.label}</span>
            {g.bars.map((b, bi) => b && (
              <span className="hb-row" key={bi} title={`${g.label} ${legend[bi] ?? ""}: ${b.text}${b.scenario ? " (your assumption)" : ""}`}>
                <span className="hb-year muted small">{legend[bi] ?? ""}</span>
                <span className="hb-track">{bar(b, bi === g.bars.length - 1 ? "now" : "prev")}</span>
                <Val p={b} />
              </span>
            ))}
          </li>
        ))}
      </ul>
      {!flat && <div className="glegend small muted" aria-hidden="true">{legend.map((l, i) => <span key={i}><i className={i === legend.length - 1 ? "now" : ""} />{l}</span>)}</div>}
    </div>
  );
}

/** shortcut: the type last picked on any chart, sent when pinning; fine while only the latest answer has a pin button. */
export const pickedView: { kind: string | null } = { kind: null };

export function SwitchChart({ node, c, flow }: { node: SpecNode; c: GenCtx; flow?: ReactNode }) {
  const uid = useId().replace(/\W/g, "");
  const title = String(node.title ?? "Chart");
  const grouped = arr(node.groups).length > 0;
  const pts = grouped ? [] : (arr(node.series).map((s) => mk(c, s, String(s?.label ?? ""))).filter(Boolean) as Pt[]);
  const groups: Grp[] = grouped
    ? arr(node.groups).map((g) => ({ label: String(g.label ?? ""), bars: arr(g.bars).map((b) => mk(c, b, `${g.label ?? ""} ${b?.label ?? ""}`)) })).filter((g) => g.bars.some(Boolean))
    : [];
  const legend = arr(node.legend).map(String);
  const nSeries = Math.max(0, ...groups.map((g) => g.bars.length));

  const kinds: Kind[] = flow ? ["flow", "bar"] : ["bar"];
  if (grouped) {
    if (nSeries >= 2) kinds.push("stacked");
    if (groups.length >= 3 && isTime(groups.map((g) => g.label))) kinds.push("line");
  } else {
    if (pts.length >= 3 && isTime(pts.map((p) => p.label))) kinds.push("line");
    if (pts.length >= 2 && pts.length <= 8 && pts.every((p) => p.value >= 0)) kinds.push("donut");
  }
  const want = (flow ? "flow" : grouped && node.stacked === true ? "stacked" : node.view ?? node.type) as Kind;
  const init: Kind = kinds.includes(want) ? want : "bar";
  const [pick, setPick] = useState<Kind>(init);
  const kind = kinds.includes(pick) ? pick : "bar";
  useEffect(() => { pickedView.kind = kind; }, [kind]);

  if (!pts.length && !groups.length) return <p className="muted small">No data.</p>;
  const scenario = pts.some((p) => p.scenario) || groups.some((g) => g.bars.some((b) => b?.scenario));
  const names = Array.from({ length: nSeries }, (_, i) => legend[i] ?? groups.map((g) => g.bars[i]?.label).find(Boolean) ?? "");

  let body: ReactNode;
  if (kind === "flow") body = flow;
  else if (grouped) {
    if (kind === "stacked") body = <StackedSvg title={title} groups={groups} legend={names} uid={uid} />;
    else if (kind === "line") {
      body = (
        <div className="gbar">
          <LineSvg title={title} labels={groups.map((g) => g.label)} series={names.map((_, i) => ({ color: COLORS[i % 6], pts: groups.map((g) => g.bars[i] ?? null) }))} uid={uid} />
          <Legend names={names} colors={names.map((_, i) => COLORS[i % 6])} />
        </div>
      );
    } else if (scenario || groups.some((g) => g.bars.some((b) => !b))) body = <HList title={title} groups={groups} legend={names} />;
    else body = <GroupedBarSvg title={title} groups={groups.map((g) => ({ label: g.label, bars: g.bars as Pt[] }))} legend={names} />;
  } else if (kind === "line") body = <LineSvg title={title} labels={pts.map((p) => p.label)} series={[{ color: "var(--c1)", pts }]} uid={uid} />;
  else if (kind === "donut") body = <DonutSvg title={title} pts={pts} uid={uid} />;
  else if (scenario) body = <HList title={title} groups={pts.map((p) => ({ label: p.label, bars: [p] }))} legend={[]} />;
  else body = <BarSvg title={title} points={pts} />;

  return (
    <div className="cs">
      {kinds.length > 1 && (
        <div role="group" aria-label="Chart type" className="seg cs-seg">
          {kinds.map((k) => <button key={k} type="button" aria-pressed={k === kind} className={k === kind ? "on" : ""} onClick={() => { setPick(k); pickedView.kind = k; }}>{KIND_LABEL[k]}</button>)}
        </div>
      )}
      {body}
      {scenario && <p className="muted small cs-sc"><i className="cs-key" aria-hidden="true" /> Hatched or dashed: your assumption.</p>}
      {grouped && kind === "bar" && <p className="muted small">Tap a bar to see the bookings behind it.</p>}
      {node.note && <p className="muted small cs-note">{String(node.note)}</p>}
    </div>
  );
}

type PlanLine = { key: string; label: string; kind: string; locked?: boolean };
type Row = { id: string; label: string; value: number; tone?: "in" | "ok" | "warn" };

function planRows(lines: PlanLine[], vals: Record<string, number>, income: number, L: Record<string, string>): Row[] {
  const v = (l: PlanLine) => vals[l.key] ?? 0;
  const sum = (ls: PlanLine[]) => ls.reduce((a, l) => a + v(l), 0);
  const own = lines.filter((l) => (l.kind === "planned" || l.kind === "goal") && !l.locked);
  const fixed = lines.filter((l) => l.kind === "fixed" || (l.locked && l.kind !== "usual"));
  const usual = lines.filter((l) => l.kind === "usual");
  const left = Math.round((income - sum(lines)) * 100) / 100;
  const rows: Row[] = [{ id: "in", label: "Money in", value: income, tone: "in" }];
  own.forEach((l) => rows.push({ id: l.key, label: l.label, value: v(l) }));
  if (fixed.length) rows.push({ id: "fixed", label: "Fixed costs", value: sum(fixed) });
  if (usual.length) rows.push({ id: "usual", label: "Usual other spending", value: sum(usual) });
  rows.push({ id: "left", label: left >= 0 ? L.left ?? "Left" : L.short ?? "Short", value: Math.abs(left), tone: left >= 0 ? "ok" : "warn" });
  return rows;
}

export function LivePlan({ title, lines, vals, initial, income, L }: { title: string; lines: PlanLine[]; vals: Record<string, number>; initial: Record<string, number>; income: number; L: Record<string, string> }) {
  const rows = planRows(lines, vals, income, L);
  const base = new Map(planRows(lines, initial, income, L).map((r) => [r.id, r.value]));
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ul className="hbars lp" aria-label={`${title}: live`}>
      {rows.map((r) => {
        const chg = Math.abs(r.value - (base.get(r.id) ?? r.value)) > 0.004;
        const text = fmt(r.value, "CHF");
        return (
          <li key={r.id} title={`${r.label}: ${text}${chg ? " (your change)" : ""}`}>
            <span className="hb-label">{r.label}{chg && <span className="lp-dot" aria-hidden="true" />}</span>
            <span className="hb-track"><i className={`lp-${r.tone ?? "x"}${chg ? " chg" : ""}`} style={{ width: `${Math.max(1.5, (r.value / max) * 100)}%` }} /></span>
            <b>{text}{chg && <span className="sr-only"> (your change)</span>}</b>
          </li>
        );
      })}
    </ul>
  );
}
