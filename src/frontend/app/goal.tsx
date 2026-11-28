"use client";

/* eslint-disable @typescript-eslint/no-explicit-any */
import { useMemo, useState } from "react";
import { Icon, type Evidence } from "./components";
import type { GenCtx } from "./genui";
import { ApiError, api, figText, type Figure, type PendingAction, type SpecNode } from "./lib";

const chf = (v: number) => `CHF ${Math.round(v).toLocaleString("de-CH")}`;
const monthYear = (d: Date) => d.toLocaleDateString("en-GB", { month: "long", year: "numeric" });
const shortMonth = (d: Date) => d.toLocaleDateString("en-GB", { month: "short", year: "numeric" });
const endOfMonth = (y: number, m: number) => new Date(Date.UTC(y, m + 1, 0));
const iso = (d: Date) => d.toISOString().slice(0, 10);
const down10 = (v: number) => Math.floor(v / 10) * 10;
const up10 = (v: number) => Math.ceil(v / 10) * 10;

function evOf(f: Figure | undefined, title: string): Evidence | null {
  if (!f) return null;
  const api_ = f.source_api && f.source_api !== "bookings" ? f.source_api : null;
  if (!f.source_booking_ids?.length && !f.source_document && !api_) return null;
  return { title: f.label || title, valueText: figText(f), ids: f.source_booking_ids ?? [], document: f.source_document, quote: f.source_quote, api: api_, parts: f.parts };
}

export function Cite({ f, text, title, onEvidence }: { f?: Figure; text?: string; title: string; onEvidence: (e: Evidence) => void }) {
  const ev = evOf(f, title);
  const shown = text ?? (f ? figText(f) : "");
  if (!ev || !f) return <b>{shown}</b>;
  return <button type="button" className="chip" onClick={() => onEvidence(ev)}>{shown}<sup>{f.id.replace("F", "")}</sup></button>;
}

export type GoalView = {
  name: string;
  target: number;
  saved: number;
  by: string | null;
  monthly: number | null;
  plan?: string | null;
  account?: string;
  targetFig?: Figure;
  savedFig?: Figure;
  monthlyFig?: Figure;
};

export function GoalSummary({ g, onEvidence, edited = false }: { g: GoalView; onEvidence: (e: Evidence) => void; edited?: boolean }) {
  const pct = g.target > 0 ? Math.max(0, Math.min(100, (g.saved / g.target) * 100)) : 0;
  const by = g.by ? new Date(g.by + "T00:00:00") : null;
  return (
    <div className="goalc-sum">
      <div className="goalc-head">
        <Icon name="flag" size={18} />
        <strong className="grow brk">{g.name}</strong>
      </div>
      <dl className="goalc-nums">
        <div><dt>Target</dt><dd>{edited || !g.targetFig ? <b>{chf(g.target)}</b> : <Cite f={g.targetFig} text={chf(g.target)} title={g.name} onEvidence={onEvidence} />}</dd></div>
        <div><dt>By</dt><dd><b>{by ? shortMonth(by) : "not set"}</b></dd></div>
        <div><dt>Per month</dt><dd><b>{g.monthly != null ? chf(g.monthly) : "–"}</b></dd></div>
      </dl>
      <div className="bar goalc-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(pct)} aria-label={`${g.name} progress`}><i style={{ width: `${pct}%` }} /></div>
      <p className="small goalc-prog">
        {g.savedFig ? <Cite f={g.savedFig} text={chf(g.saved)} title={g.name} onEvidence={onEvidence} /> : <b>{chf(g.saved)}</b>}
        <span className="muted"> of {chf(g.target)} saved</span>
        {g.target > 0 && g.saved >= g.target && <span className="muted"> – reached</span>}
      </p>
      <p className="goalc-foot muted">{g.account ? `Progress: balance of ${g.account}.` : "Not linked to an account yet – progress starts when you put money aside."}</p>
      {g.plan && <p className="small goalc-plan"><Icon name="check" size={14} /> {g.plan}</p>}
    </div>
  );
}

type Cut = { key: string; label: string; usual: number; fig: string };
type Option = { id: string; label: string; note: string; monthly: number; months: number };

/** How a monthly amount can be paid for: first from what is usually left, then small cuts (at most max_cut of the usual) in up to two categories. */
function fund(amount: number, free: number, cuts: Cut[], maxCut: number): { cuts: { label: string; amount: number }[]; save: number } | null {
  const fromLeft = Math.min(Math.max(free, 0), amount);
  const gap = amount - fromLeft;
  if (gap <= 0) return { cuts: [], save: amount };
  const caps = cuts.slice(0, 2).map((c) => ({ label: c.label, cap: down10(c.usual * maxCut) })).filter((c) => c.cap >= 10);
  const total = caps.reduce((a, c) => a + c.cap, 0);
  if (total < gap) return null;
  const out: { label: string; amount: number }[] = [];
  if (caps.length === 1) {
    out.push({ label: caps[0].label, amount: Math.min(caps[0].cap, up10(gap)) });
  } else {
    let a = Math.min(caps[0].cap, up10(gap / 2));
    const b = Math.min(caps[1].cap, up10(gap - a));
    if (a + b < gap) a = Math.min(caps[0].cap, up10(gap - b));
    if (a + b < gap) return null;
    out.push({ label: caps[0].label, amount: a });
    if (b > 0) out.push({ label: caps[1].label, amount: b });
  }
  return { cuts: out, save: Math.max(0, Math.round(amount - out.reduce((s, c) => s + c.amount, 0))) };
}

function cutLabel(f: { cuts: { label: string; amount: number }[]; save: number }): string {
  const bits = [f.cuts.map((c, i) => `${i ? "" : "Cut "}${c.label} by ${chf(c.amount)}`).join(" and ")].filter(Boolean);
  if (f.save > 0) bits.push(`save ${chf(f.save)}`);
  else return `${bits.join("")} to save ${chf(f.cuts.reduce((a, c) => a + c.amount, 0))}/month`;
  return bits.join(" + ");
}

export function GoalCard({ node, c }: { node: SpecNode; c: GenCtx }) {
  const name = String(node.name ?? "Savings goal");
  const saved = Number(node.saved ?? 0);
  const left = Number(node.left ?? 0);
  const free = Math.max(0, left);
  const maxCut = Math.min(Number(node.max_cut ?? 0.25), 0.3);
  const cuts: Cut[] = Array.isArray(node.items) ? node.items : [];
  const by0 = new Date(String(node.by) + "T00:00:00");
  const months0 = Math.max(1, Number(node.months ?? 12));
  const start = useMemo(() => new Date(Date.UTC(by0.getFullYear(), by0.getMonth() - months0, 1)), [node]); // eslint-disable-line react-hooks/exhaustive-deps
  const [target, setTarget] = useState<number>(Number(node.target ?? 0));
  const [months, setMonths] = useState<number>(months0);
  const [picked, setPicked] = useState<string>("");
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [done, setDone] = useState<"" | "saved" | "pinned">("");

  const rest = Math.max(0, target - saved);
  const monthly = Math.ceil(rest / months);
  const byDate = endOfMonth(start.getUTCFullYear(), start.getUTCMonth() + months);
  const edited = target !== Number(node.target) || months !== months0;
  const tStep = target <= 2000 ? 50 : target <= 10000 ? 100 : 500;
  const tMax = Math.max(up10(Number(node.target) * 3), 1000);
  const mMin = Math.max(10, Math.ceil(rest / 60));
  const mMax = Math.max(mMin + 10, up10(rest));

  const options: Option[] = useMemo(() => {
    const out: Option[] = [];
    if (rest <= 0) return out;
    const direct = free >= monthly;
    out.push({
      id: "save", label: `Save ${chf(monthly)}/month`, monthly, months,
      note: direct ? `Fits in what is usually left (${chf(free)} a month).` : left < 0 ? `Needs a cut first: you usually spend ${chf(-left)} a month more than comes in.` : `${chf(monthly - free)} more than you usually have left.`,
    });
    if (!direct) {
      const f = fund(monthly, free, cuts, maxCut);
      if (f && f.cuts.length) out.push({ id: "cut", label: cutLabel(f), monthly, months, note: `Small cuts, at most ${Math.round(maxCut * 100)} % of your usual spending.` });
    }
    const capFund = cuts.slice(0, 2).reduce((a, x) => a + down10(x.usual * maxCut), 0);
    const p = direct ? down10(monthly * 0.7) : down10(Math.min(free + capFund, monthly) * 0.8);
    if (p >= 10 && p < monthly) {
      const m2 = Math.ceil(rest / p);
      if (m2 <= 120 && m2 > months) {
        const d2 = endOfMonth(start.getUTCFullYear(), start.getUTCMonth() + m2);
        const f2 = p > free ? fund(p, free, cuts, maxCut) : null;
        out.push({ id: "later", label: `Later date: ${chf(p)}/month until ${shortMonth(d2)}`, monthly: p, months: m2, note: f2 && f2.cuts.length ? `${cutLabel(f2)}.` : `Gentler on your month.` });
      }
    }
    return out.slice(0, 3);
  }, [rest, monthly, months, free, left, cuts, maxCut, start]);

  const chosen = options.find((o) => o.id === picked);
  const g: GoalView = {
    name, target, saved, by: iso(byDate), monthly, account: String(node.account ?? ""),
    targetFig: c.figs.get(node.fig_target), savedFig: node.fig_value ? c.figs.get(node.fig_value) : undefined,
  };

  async function post(body: Record<string, unknown>): Promise<PendingAction | null> {
    setErr("");
    try {
      return await api<PendingAction>("/api/actions", c.token ?? null, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "That did not work, please try again.");
      return null;
    }
  }
  async function keep() {
    const o = chosen ?? options[0];
    if (!o) return;
    setBusy("save");
    const end = endOfMonth(start.getUTCFullYear(), start.getUTCMonth() + o.months);
    const pa = await post({ kind: "save_goal", goal: { ...(node.save ?? {}), name, target, by: iso(end), monthly: o.monthly, plan: o.label } });
    setBusy("");
    if (pa) { c.review?.(pa); setDone("saved"); }
  }
  async function pin() {
    setBusy("pin");
    const pa = await post({ kind: "goal_widget", title: `Goal: ${name}`, goal: { ...(node.save ?? {}), name, target, by: iso(byDate) } });
    setBusy("");
    if (pa) { c.review?.(pa); setDone("pinned"); }
  }
  const pick = (o: Option) => {
    setPicked(o.id);
    if (o.id === "later") setMonths(o.months);
  };

  return (
    <section className="goalc" aria-label={`Goal: ${name}`}>
      <GoalSummary g={g} onEvidence={c.evidence} edited={edited} />
      {node.date_missing && !edited && <p className="small goalc-ask">Pick a date below, or tap one of the dates in the chat.</p>}

      <div className="goalc-adjust">
        <label className="goalc-sl">
          <span><span className="muted">Target</span> <b>{chf(target)}</b></span>
          <input type="range" min={tStep} max={tMax} step={tStep} value={target} onChange={(e) => { setTarget(Number(e.target.value)); setPicked(""); }} aria-label="Target in CHF" />
        </label>
        <label className="goalc-sl">
          <span><span className="muted">By</span> <b>{monthYear(byDate)}</b> <span className="muted small">({months} {months === 1 ? "month" : "months"})</span></span>
          <input type="range" min={1} max={Math.max(60, months0)} step={1} value={months} onChange={(e) => { setMonths(Number(e.target.value)); setPicked(""); }} aria-label="Months until the goal" />
        </label>
        {rest > 0 && (
          <label className="goalc-sl">
            <span><span className="muted">Per month</span> <b>{chf(monthly)}</b></span>
            <input type="range" min={mMin} max={mMax} step={10} value={Math.min(mMax, Math.max(mMin, monthly))}
              onChange={(e) => { setMonths(Math.max(1, Math.ceil(rest / Math.max(1, Number(e.target.value))))); setPicked(""); }} aria-label="CHF per month" />
          </label>
        )}
        {edited && <button type="button" className="linklike small" onClick={() => { setTarget(Number(node.target)); setMonths(months0); setPicked(""); }}>Back to my numbers</button>}
      </div>

      {options.length > 0 && (
        <div className="goalc-opts" role="radiogroup" aria-label="Ways to reach it">
          <p className="small"><strong>Ways to reach it</strong> <span className="muted">– from your last three months</span></p>
          {options.map((o) => (
            <button key={o.id} type="button" role="radio" aria-checked={picked === o.id} className={`goalc-opt${picked === o.id ? " on" : ""}`} onClick={() => pick(o)}>
              <span className="goalc-radio" aria-hidden="true" />
              <span className="grow"><span className="goalc-ol">{o.label}</span><span className="muted small goalc-on">{o.note}</span></span>
            </button>
          ))}
          <p className="goalc-foot muted">
            What is usually left: <Cite f={c.figs.get(arr(node.sources).find((s) => s.label === "left")?.fig)} text={left >= 0 ? chf(left) : `−${chf(-left)}`} title="Usually left" onEvidence={c.evidence} />
            {cuts.slice(0, 2).map((x) => <span key={x.key}> · {x.label} usually <Cite f={c.figs.get(x.fig)} text={chf(x.usual)} title={x.label} onEvidence={c.evidence} /></span>)}
            . Calculations from your own bookings, not advice.
          </p>
        </div>
      )}

      {err && <p className="warn small">{err}</p>}
      <div className="goalc-btns">
        <button type="button" className="mini" disabled={!!busy || rest <= 0} onClick={keep}>
          {busy === "save" ? "One moment..." : chosen ? "Keep this plan" : "Save goal"}
        </button>
        <button type="button" className="ghost mini" disabled={!!busy} onClick={pin}><Icon name="plus" size={14} /> Add to dashboard</button>
      </div>
      {done === "saved" && <p className="muted small">Check the details and confirm – then it shows in My goals.</p>}
    </section>
  );
}

const arr = (v: any): any[] => (Array.isArray(v) ? v : []);

export function hasGoal(node: SpecNode | null | undefined): boolean {
  if (!node || typeof node !== "object") return false;
  if (node.type === "goal") return true;
  return arr(node.children).some((ch) => hasGoal(ch));
}
